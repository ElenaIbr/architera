"""Infer local Android dependency candidates from syntax, never a resolved call graph."""

from collections import Counter, defaultdict

from architera.models.android.architecture import (
    DependencyHint,
    FileArchitecture,
    ModuleArchitectureMetrics,
)
from architera.models.source import SourceFact

DECLARATIONS = {"class", "interface", "object", "enum", "record", "global"}
SCALARS = {
    "int",
    "float",
    "double",
    "long",
    "short",
    "byte",
    "boolean",
    "char",
    "String",
    "Int",
    "Float",
    "Double",
    "Long",
    "Short",
    "Byte",
    "Boolean",
    "Char",
    "Integer",
    "Unit",
    "Any",
    "Object",
}
# Keep traditional file indicators separate from richer opt-in inference.
NETWORK_PACKAGES = ("retrofit2", "okhttp3", "io.ktor.client")
DATABASE_PACKAGES = (
    "androidx.room",
    "android.database",
    "app.cash.sqldelight",
    "com.squareup.sqldelight",
    "net.sqlcipher",
)
FRAMEWORKS = {
    "Hilt": ("dagger.hilt", "androidx.hilt"),
    "Dagger": ("dagger",),
    "Koin": ("org.koin",),
    "Firebase": ("com.google.firebase",),
    "network": (
        *NETWORK_PACKAGES,
        "java.net.HttpURLConnection",
        "com.android.volley",
        "com.google.firebase.firestore",
        "com.google.firebase.database",
    ),
    "persistence": (
        *DATABASE_PACKAGES,
        "androidx.datastore",
        "android.content.SharedPreferences",
        "io.realm",
    ),
    "android": ("android", "androidx"),
    "presentation": (
        "android.app.Activity",
        "android.app.Fragment",
        "android.view",
        "androidx.activity",
        "androidx.fragment",
        "androidx.appcompat.app",
        "androidx.lifecycle.ViewModel",
        "androidx.lifecycle.AndroidViewModel",
        "androidx.compose",
    ),
}


def frameworks(name: str) -> set[str]:
    """Qualified names are stronger evidence than conventional suffixes."""
    result = {
        label
        for label, prefixes in FRAMEWORKS.items()
        if any(name == prefix or name.startswith(prefix + ".") for prefix in prefixes)
    }
    if "Hilt" in result:
        result.discard("Dagger")
    return result


# A duplicate qualified declaration (e.g. build variants) is intentionally ambiguous.
type Index = dict[str, list[tuple[str, FileArchitecture, str]]]


def _resolve(
    reference: str, package: str, imports: dict[str, set[str]], wildcards: set[str], index: Index
) -> tuple[str, str]:
    if "." in reference:
        names = {reference}
        match = "qualified"
    elif reference in imports:
        names = imports[reference]
        match = "imported"
    else:
        local = f"{package}.{reference}" if package else reference
        if local in index:
            names = {local}
        else:
            names = {
                f"{prefix}.{reference}" for prefix in wildcards if f"{prefix}.{reference}" in index
            }
        match = "unresolved"
    if not names:
        return reference, "unresolved"
    if len(names) != 1:
        return reference, "ambiguous"
    name = next(iter(names))
    if len(index.get(name, ())) > 1:
        return reference, "ambiguous"
    return name, "candidate" if name in index else match


def _reference(fact: SourceFact) -> str | None:
    if fact.kind in {
        "base",
        "implements",
        "type",
        "new",
        "call",
        "method_call",
        "receiver",
        "annotation",
        "constructor_annotation",
    }:
        return fact.name
    return fact.type_name


def _usage_indicators(fact: SourceFact, name: str, wildcards: set[str]) -> set[str]:
    """Describe possible uses independently of module and layer matching."""
    tags: set[str] = set()
    short = name.rsplit(".", 1)[-1]
    if fact.kind == "parameter":
        tags.add("constructor_parameter")
    if (
        fact.kind == "call"
        and fact.name == "inject"
        and any(path.startswith("org.koin.") for path in wildcards)
    ):
        tags.add("Koin")
    if fact.argument_to and (
        fact.kind == "new" or fact.argument_to.rsplit(".", 1)[-1][0].isupper()
    ):
        tags.add("possible_manual_wiring")
    if fact.kind == "annotation" and short == "Singleton":
        tags.add("singleton_annotation")
    if fact.kind == "constructor_annotation" and short == "Inject":
        tags.add("constructor_injection")
    if short == "HiltViewModel" and fact.kind == "annotation":
        tags.update({"Hilt", "presentation"})
    if fact.kind == "base" and short in {
        "ViewModel",
        "AndroidViewModel",
        "Activity",
        "Fragment",
        "AppCompatActivity",
        "ComponentActivity",
    }:
        tags.add("presentation")
    if short in {
        "application",
        "applicationContext",
        "getApplicationContext",
        "getApplication",
        "Application",
    }:
        tags.add("application_state")
    if short == "HttpURLConnection":
        tags.add("network")
    if fact.kind == "new":
        tags.add("direct_construction")
    if fact.kind == "call" and short[0].isupper():
        tags.add("possible_construction")
    if fact.kind == "receiver" and short in {"INSTANCE", "Companion"}:
        tags.add("possible_global_reference")
    return tags


def _infer(source: FileArchitecture, module: str, index: Index) -> None:
    imports: dict[str, set[str]] = defaultdict(set)
    wildcards: set[str] = set()
    signals: dict[str, set[str]] = defaultdict(set)
    package = source.package
    for fact in source.facts:
        if fact.kind == "import":
            if fact.name.endswith(".*"):
                wildcards.add(fact.name[:-2])
            else:
                imports[fact.alias or fact.name.rsplit(".", 1)[-1]].add(fact.name)
        if fact.kind in {"object", "companion", "global", "static_field"}:
            signals[fact.owner or fact.name].add("global_declaration")

    seen: set[tuple[str, int, str]] = set()
    for fact in source.facts:
        reference = _reference(fact)
        if not reference:
            continue
        owner = fact.owner or "<file>"
        name, match = _resolve(reference, package, imports, wildcards, index)
        if match == "unresolved" and reference in SCALARS:
            continue
        # A Kotlin constructor property also declares a parameter on the same line.
        key = (owner, fact.line, reference)
        if fact.kind in {"property", "type"} and key in seen:
            continue
        if fact.kind == "parameter":
            seen.add(key)
        tags = frameworks(name)
        target_module = target_path = None
        if match == "candidate":
            target_module, target, kind = index[name][0]
            target_path = target.path
            if target_module != module:
                tags.add("cross_module")
            if (
                source.layer_hints
                and target.layer_hints
                and set(source.layer_hints).isdisjoint(target.layer_hints)
            ):
                tags.add("cross_layer_hint")
            if fact.kind == "receiver":
                if kind in {"object", "global"}:
                    tags.add("global_reference")
                elif any(
                    item.owner == name.rsplit(".", 1)[-1]
                    and item.kind in {"static_field", "companion"}
                    for item in target.facts
                ):
                    tags.add("possible_global_reference")
        tags.update(_usage_indicators(fact, name, wildcards))
        if (
            fact.kind in {"receiver", "call", "method_call"}
            and not tags
            and match == "unresolved"
            and reference[0].islower()
        ):
            continue
        signals[owner].update(tags)
        source.dependencies.append(
            DependencyHint(
                owner=owner,
                reference=reference,
                line=fact.line,
                kind=fact.kind,
                match=match,
                target_module=target_module,
                target_path=target_path,
                indicators=sorted(tags),
            )
        )

    for owner, tags in signals.items():
        if "constructor_parameter" in tags and "constructor_injection" not in tags:
            tags.add("possible_manual_injection")
        if len(tags & {"network", "persistence", "presentation"}) >= 2:
            tags.add("mixed_responsibilities")
        if tags & {"global_reference", "application_state"} or (
            tags & {"direct_construction", "possible_construction"}
            and tags & {"network", "persistence", "Firebase"}
        ):
            tags.add("possible_test_barrier")
        if tags:
            source.indicators[owner] = sorted(tags)


def infer_dependencies(modules: list[ModuleArchitectureMetrics]) -> None:
    """Index top-level symbols once, then match uses independently of module scan order."""
    index: Index = defaultdict(list)
    for module in modules:
        for source in module.sources:
            package = source.package
            for fact in source.facts:
                if fact.kind in DECLARATIONS and not fact.owner:
                    key = f"{package}.{fact.name}" if package else fact.name
                    index[key].append((module.module, source, fact.kind))
    for module in modules:
        counts: Counter[str] = Counter()
        imported: Counter[str] = Counter()
        for source in module.sources:
            _infer(source, module.module, index)
            imported.update(
                {tag for f in source.facts if f.kind == "import" for tag in frameworks(f.name)}
            )
            counts.update(tag for tags in source.indicators.values() for tag in tags)
        module.indicator_counts = dict(sorted(counts.items()))
        module.framework_import_files = dict(sorted(imported.items()))
