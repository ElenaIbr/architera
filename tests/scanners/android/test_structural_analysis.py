"""Local syntax and Android coupling evidence, including disclosure boundaries."""

import json
from pathlib import Path

import pytest

from architera.analysis.analyzer import ArchitectureAnalyzer
from architera.context.builder import SUMMARY_BYTES, build_context_json, build_repository_context
from architera.models.android.module import AndroidModule
from architera.models.file import FileInventoryEntry
from architera.models.snapshot import RepositorySnapshot
from architera.scanners.android import architecture
from architera.scanners.android.architecture import scan_architecture
from architera.scanners.common.files import scan_files
from architera.scanners.repository import scan_repository
from architera.scanners.source.structure import parse_source


def write(root: Path, path: str, text: str) -> Path:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def scan(root: Path):
    warnings = []
    data = scan_architecture(
        root, [AndroidModule(name=":", path=".")], scan_files(root, warnings), warnings
    )
    return data.modules[0], warnings


def test_kotlin_declarations_and_ranges():
    facts, status = parse_source(
        """package app.feature
import remote.User as Customer
import other.*
interface Contract
enum class Mode { ON, OFF }
object Graph
val shared = Graph
class Feature @Inject constructor(val user: Customer, id: Int) : Base(), Contract {
    private val store: Store? = null
    companion object
}
""",
        ".kt",
    )
    assert status == "parsed"
    names = {(f.kind, f.name) for f in facts}
    assert {
        ("package", "app.feature"),
        ("import", "other.*"),
        ("object", "Graph"),
        ("global", "shared"),
        ("interface", "Contract"),
        ("enum", "Mode"),
        ("base", "Base"),
        ("base", "Contract"),
        ("companion", "Companion"),
        ("constructor_annotation", "Inject"),
    } <= names
    assert next(f.alias for f in facts if f.name == "remote.User") == "Customer"
    assert {(f.name, f.type_name) for f in facts if f.kind == "parameter"} == {
        ("user", "Customer"),
        ("id", "Int"),
    }
    assert {(f.name, f.type_name) for f in facts if f.kind == "property"} == {
        ("user", "Customer"),
        ("store", "Store"),
    }
    feature = next(f for f in facts if f.kind == "class")
    assert (feature.line, feature.end_line) == (8, 11)


def test_java_legacy_and_modern_declarations():
    facts, status = parse_source(
        """package example;
import java.util.*;
import static example.Graph.INSTANCE;
@Singleton class Hub extends Application implements One, Two {
    static final Hub INSTANCE = new Hub();
    private Api network;
    @Inject Hub(@Named("hidden") Api api) { this.network = api; }
}
interface One {}
enum Mode { OPEN, CLOSED }
record Entry(String name) {}
""",
        ".java",
    )
    assert status == "parsed"
    assert {
        ("import", "java.util.*"),
        ("import", "example.Graph.INSTANCE"),
        ("base", "Application"),
        ("implements", "One"),
        ("implements", "Two"),
        ("field", "network"),
        ("new", "Hub"),
        ("static_field", "INSTANCE"),
        ("annotation", "Singleton"),
        ("constructor_annotation", "Inject"),
        ("record", "Entry"),
        ("interface", "One"),
        ("enum", "Mode"),
    } <= {(f.kind, f.name) for f in facts}
    assert ("api", "Api") in {(f.name, f.type_name) for f in facts if f.kind == "parameter"}
    assert "hidden" not in str(facts)


@pytest.mark.parametrize(
    ("filename", "source"),
    [
        (
            "Quiet.kt",
            '''/* class FakeRepository : ViewModel() */
val note = """object FooMapper import retrofit2.Api @HiltViewModel Fake()"""
class Quiet
''',
        ),
        (
            "Quiet.java",
            """// import dagger.Module;
class Quiet { String note = "new FakeRepository() androidx.room.Db"; }
""",
        ),
    ],
)
def test_comments_and_literals_do_not_create_indicators(tmp_path, filename, source):
    write(tmp_path, filename, source)
    module, warnings = scan(tmp_path)
    assert not warnings
    assert not module.evidence
    assert "Fake" not in module.model_dump_json()
    assert not module.sources[0].dependencies


def test_unconventional_feature_combines_responsibilities(tmp_path):
    write(
        tmp_path,
        "src/main/kotlin/messaging/Hub.kt",
        """package messaging
import androidx.lifecycle.ViewModel as VM
import androidx.room.RoomDatabase
import com.google.firebase.firestore.FirebaseFirestore as Store
import dagger.hilt.android.lifecycle.HiltViewModel
import javax.inject.Inject
@HiltViewModel
class ChatManager @Inject constructor(private val db: RoomDatabase) : VM() {
    val api = Store.getInstance()
    fun send() = Shared.flush()
}
object Shared
""",
    )
    module, warnings = scan(tmp_path)
    assert not warnings
    source = module.sources[0]
    assert not source.layer_hints
    assert source.package == "messaging"
    assert {
        "Hilt",
        "constructor_injection",
        "android",
        "Firebase",
        "network",
        "persistence",
        "global_reference",
        "presentation",
        "mixed_responsibilities",
        "possible_test_barrier",
    } <= set(source.indicators["ChatManager"])
    assert "possible_manual_injection" not in source.indicators["ChatManager"]
    assert not module.repository_files
    assert not module.use_case_files


def test_legacy_java_single_module(tmp_path):
    write(
        tmp_path,
        "src/Hub.java",
        """import android.app.Application;
import okhttp3.OkHttpClient;
import android.database.sqlite.SQLiteDatabase;
class Hub extends Application {
  static Hub INSTANCE;
  SQLiteDatabase db;
  Hub(Service service) { new OkHttpClient(); }
}
""",
    )
    module, warnings = scan(tmp_path)
    assert not warnings
    source = module.sources[0]
    assert {
        "global_declaration",
        "direct_construction",
        "network",
        "persistence",
        "possible_manual_injection",
        "application_state",
        "mixed_responsibilities",
    } <= set(source.indicators["Hub"])
    assert any(
        edge.reference == "Service" and edge.match == "unresolved" for edge in source.dependencies
    )


def test_cross_module_alias_and_normalized_layer_hints(tmp_path):
    for name in ("app", "storage"):
        write(tmp_path, name + "/build.gradle", "plugins { id 'com.android.library' }")
    write(tmp_path, "app/src/main/AndroidManifest.xml", "<manifest/>")
    write(
        tmp_path,
        "app/src/main/ui/Foo.kt",
        """package chat.presentation
import lib.domain.Cache as Storage
class Foo(private val state: Storage)
""",
    )
    write(tmp_path, "storage/src/main/Cache.java", "package lib.domain; public class Cache {}")
    snapshot = scan_repository(tmp_path)
    assert snapshot.android
    app, storage = snapshot.android.architecture.modules
    assert app.sources[0].layer_hints == ["presentation"]
    assert storage.sources[0].layer_hints == ["domain"]
    edge = app.sources[0].dependencies[0]
    assert edge.match == "candidate" and edge.target_module == ":storage"
    assert edge.target_path == "storage/src/main/Cache.java"
    assert {"cross_module", "cross_layer_hint"} <= set(edge.indicators)
    assert RepositorySnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot


def test_ambiguous_wildcards_never_resolve_arbitrarily(tmp_path):
    for package in ("a", "b"):
        write(tmp_path, package + "/Thing.kt", f"package {package}\nclass Thing")
    write(tmp_path, "X.kt", "import a.*\nimport b.*\nclass X(val t: Thing)")
    module, _ = scan(tmp_path)
    edge = next(s for s in module.sources if s.path == "X.kt").dependencies[0]
    assert edge.match == "ambiguous" and edge.target_path is None


def test_partial_and_failed_parses_keep_other_files(tmp_path, monkeypatch):
    write(tmp_path, "Bad.kt", "class ValidRepository\nclass Unfinished(")
    write(tmp_path, "Broken.java", "class Crash {}")
    write(tmp_path, "OK.kt", "class Fine")

    def parse(content, extension, limit):
        if extension == ".java":
            raise RuntimeError("sensitive diagnostic")
        return parse_source(content, extension, limit)

    monkeypatch.setattr(architecture, "parse_source", parse)
    module, warnings = scan(tmp_path)
    assert module.coverage == {"partial": 1, "failed": 1, "parsed": 1}
    assert module.repository_files == ["Bad.kt"]
    assert warnings and "sensitive diagnostic" not in str(warnings) + module.model_dump_json()


def test_extraction_limits_and_test_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(architecture, "MAX_TOTAL_FACTS", 3)
    write(tmp_path, "A.kt", "\n".join(f"class C{i}" for i in range(10)))
    write(tmp_path, "B.kt", "class Skipped")
    write(tmp_path, "src/androidInstrumentedTest/Fake.kt", "class FakeRepository")
    module, warnings = scan(tmp_path)
    assert warnings and module.coverage == {"limited": 1, "skipped": 1}
    assert len(module.sources[0].facts) == 3
    assert "Fake" not in module.model_dump_json()


def test_access_checks_before_parsing(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    target = write(tmp_path, "elsewhere/Private.kt", "class Secret")
    (root / "Link.kt").symlink_to(target)
    (root / "escape").symlink_to(target.parent, target_is_directory=True)
    (root / "Hard.kt").hardlink_to(target)
    write(root, ".aws/Private.kt", "class Secret")
    write(root, ".env.config.kt", "class Secret")
    write(root, "Long.kt", "x" * 131073)
    (root / "Binary.kt").write_bytes(b"\x00")
    (root / "Invalid.kt").write_bytes(b"\xff")
    paths = [
        "Link.kt",
        "escape/Private.kt",
        "Hard.kt",
        ".aws/Private.kt",
        ".env.config.kt",
        "Long.kt",
        "Binary.kt",
        "Invalid.kt",
        "../elsewhere/Private.kt",
        str(target),
    ]
    files = [FileInventoryEntry(path=p, extension=".kt", size_bytes=1) for p in paths]
    monkeypatch.setattr(
        architecture, "parse_source", lambda *a, **kw: pytest.fail("unexpected read")
    )
    warnings = []
    result = scan_architecture(root, [AndroidModule(name=":", path=".")], files, warnings)
    assert warnings
    assert set(result.modules[0].coverage) == {"skipped"}
    assert "Secret" not in result.model_dump_json()


def test_only_authorized_summary_reaches_analyzer(tmp_path, analysis, llm, structured_llm):
    write(tmp_path, "build.gradle", "plugins { id 'com.android.application' }")
    write(tmp_path, "src/main/AndroidManifest.xml", "<manifest/>")
    write(
        tmp_path,
        "src/main/Hub.kt",
        """package hidden.packageid
import hidden.Contract as PrivateAlias
class SecretSymbol(val api: PrivateAlias) {
    val name = "synthetic-private-value"
}
""",
    )
    snapshot = scan_repository(tmp_path)
    assert snapshot.android
    local = snapshot.model_dump_json()
    assert "SecretSymbol" in local and "synthetic-private-value" not in local
    assert "structural_summary" not in build_repository_context(snapshot)["android"]
    structured_llm.invoke.return_value = analysis
    for allowed in (False, True):
        ArchitectureAnalyzer(llm).analyze(snapshot, allow_structural_summary=allowed)
        message = structured_llm.invoke.call_args.args[0][-1].content
        assert ("structural_summary" in message) == allowed
        assert ("possible_manual_injection" in message) == allowed
        for value in (
            "SecretSymbol",
            "PrivateAlias",
            "hidden.packageid",
            "synthetic-private-value",
        ):
            assert value not in message
    assert structured_llm.invoke.call_count == 2
    snapshot.android.architecture.modules *= 100
    context = json.loads(build_context_json(snapshot, allow_structural_summary=True))
    summary = context["android"]["structural_summary"]
    assert summary["truncated"] and len(summary["modules"]) <= 12
    assert len(json.dumps(summary).encode()) <= SUMMARY_BYTES
    assert summary["modules"][0]["examples"][0]["path"] == "src/main/Hub.kt"
    assert summary["modules"][0]["coverage"] == {"parsed": 1}


def test_annotation_and_qualified_koin_calls(tmp_path):
    write(
        tmp_path,
        "Bindings.kt",
        """import dagger.Module
import org.koin.core.component.inject
import javax.inject.Singleton
@Module
@Singleton
class Bindings {
    val api: Service by inject()
}
""",
    )
    module, warnings = scan(tmp_path)
    assert not warnings
    assert module.dependency_injection_frameworks == ["Dagger", "Koin"]
    assert module.framework_import_files == {"Dagger": 1, "Koin": 1}
    tags = module.sources[0].indicators["Bindings"]
    assert {"Dagger", "Koin", "singleton_annotation"} <= set(tags)


@pytest.mark.parametrize(
    ("filename", "source", "kind"),
    [
        ("Wire.java", "class Wire { void f() { new Hub(new Db()); } }", "new"),
        ("Wire.kt", "class Wire {\nfun f() = Hub(Db())\n}\n", "call"),
    ],
)
def test_direct_manual_wiring(tmp_path, filename, source, kind):
    write(tmp_path, filename, source)
    module, warnings = scan(tmp_path)
    assert not warnings
    file = module.sources[0]
    assert any(f.name == "Db" and f.kind == kind and f.argument_to == "Hub" for f in file.facts)
    assert "possible_manual_wiring" in file.indicators["Wire"]


def test_distinct_owners_and_unused_imports_do_not_imply_mixed_roles(tmp_path):
    write(
        tmp_path,
        "Pair.kt",
        """import retrofit2.Retrofit
import androidx.room.RoomDatabase
import com.google.firebase.Firebase
class Alpha(val api: Retrofit)
class Beta(val db: RoomDatabase)
class EmptyRepository(val count: Int)
""",
    )
    module, _ = scan(tmp_path)
    assert module.repository_files == ["Pair.kt"]
    assert "Firebase" in module.framework_import_files
    assert "Firebase" not in module.indicator_counts
    assert "mixed_responsibilities" not in module.indicator_counts
    assert "EmptyRepository" not in module.sources[0].indicators


def test_parser_failure_and_expanded_categories_do_not_leak_to_default_context(
    tmp_path, monkeypatch
):
    write(tmp_path, "build.gradle", "plugins { id 'com.android.application' }")
    write(tmp_path, "src/main/AndroidManifest.xml", "<manifest/>")
    write(
        tmp_path, "Hidden.kt", "import com.google.firebase.database.FirebaseDatabase\nclass Hidden"
    )
    snapshot = scan_repository(tmp_path)
    assert snapshot.android.architecture.modules[0].framework_import_files["Firebase"] == 1
    assert "Hidden.kt" not in build_context_json(snapshot)
    monkeypatch.setattr(architecture, "MAX_FILES", 0)
    limited = scan_repository(tmp_path)
    assert limited.android.warnings
    assert "Structural analysis incomplete" not in build_context_json(limited)
    assert "skipped" in build_context_json(limited, allow_structural_summary=True)


def test_one_production_read_and_parse_across_ui_and_architecture(tmp_path, monkeypatch):
    from unittest.mock import Mock

    write(tmp_path, "build.gradle", "plugins { id 'com.android.application' }")
    write(tmp_path, "src/main/AndroidManifest.xml", "<manifest/>")
    write(tmp_path, "src/main/Main.kt", "class Main : Activity()")
    read = Mock(wraps=architecture.read_local_text)
    parse = Mock(wraps=architecture.parse_source)
    monkeypatch.setattr(architecture, "read_local_text", read)
    monkeypatch.setattr(architecture, "parse_source", parse)
    snapshot = scan_repository(tmp_path)
    read.assert_called_once()
    parse.assert_called_once()
    assert snapshot.android.ui.modules[0].activity_files == ["src/main/Main.kt"]
    assert snapshot.android.ui.modules[0].evidence == ["build.gradle", "src/main/Main.kt"]


def test_android_without_gradle_has_unassigned_local_evidence(tmp_path):
    write(tmp_path, "AndroidManifest.xml", "<manifest/>")
    write(tmp_path, "src/Old.java", "class Old { void show(){ getApplicationContext(); } }")
    snapshot = scan_repository(tmp_path)
    assert not snapshot.android.modules
    (module,) = snapshot.android.architecture.modules
    assert module.module == "<unassigned>"
    assert module.indicator_counts["application_state"] == 1
    assert "<unassigned>" not in build_context_json(snapshot)


def test_same_package_build_variants_are_ambiguous(tmp_path):
    for flavor in ["debug", "release"]:
        write(tmp_path, f"src/{flavor}/Backend.kt", "package chat\nclass Backend")
    write(tmp_path, "src/main/Screen.kt", "package chat\nclass Screen(val backend: Backend)")
    module, _ = scan(tmp_path)
    consumer = next(s for s in module.sources if s.path.endswith("Screen.kt"))
    (edge,) = consumer.dependencies
    assert edge.match == "ambiguous" and edge.target_path is None


def test_summary_prioritizes_coupling_and_keeps_owners_distinct(tmp_path):
    write(tmp_path, "build.gradle", "plugins { id 'com.android.application' }")
    write(tmp_path, "src/main/AndroidManifest.xml", "<manifest/>")
    for name in ("A", "B"):
        write(tmp_path, f"{name}.kt", f"class {name}(val service: Api)")
    write(
        tmp_path,
        "Z.kt",
        """import retrofit2.Retrofit
import androidx.room.RoomDatabase
import dagger.Module
class Hub(val db: RoomDatabase,val web: Retrofit)
@Module class Wiring
""",
    )
    summary = json.loads(
        build_context_json(scan_repository(tmp_path), allow_structural_summary=True)
    )
    examples = summary["android"]["structural_summary"]["modules"][0]["examples"]
    assert len(examples) == 2
    assert examples[0]["path"] == "Z.kt"
    assert "mixed_responsibilities" in examples[0]["possible_indicators"]
    assert "Dagger" not in examples[0]["possible_indicators"]
    assert examples[0]["indicator_lines"] == [4]


def test_java_global_state_reference(tmp_path):
    write(tmp_path, "App.java", "class App { static App INSTANCE; }")
    write(tmp_path, "Foo.java", "class Foo { void f() { App.INSTANCE.send(); } }")
    module, _ = scan(tmp_path)
    assert module.indicator_counts["possible_global_reference"] == 1


def test_parser_deadline_is_reported_as_limited(monkeypatch):
    from architera.scanners.source import structure

    monkeypatch.setattr(structure, "MAX_PARSE_SECONDS", 0)
    facts, status = parse_source("class Example", ".kt")
    assert status == "limited"
    assert facts == []
