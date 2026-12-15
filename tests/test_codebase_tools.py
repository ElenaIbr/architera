"""Functional and security tests for codebase investigation tools."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from architera.codebase.access import RepositoryAccess
from architera.codebase.policy import (
    AccessPolicy,
    CodebaseAccessError,
    is_safe_relative_path,
    is_sensitive_path,
)
from architera.codebase.tools import CodebaseTools
from architera.models.snapshot import RepositorySnapshot

SCREEN = "feature/cases/Screen.kt"
VIEW_MODEL = "feature/cases/CaseViewModel.kt"
NAVIGATION = "core/navigation/Navigator.kt"


def make_snapshot(*paths):
    snapshot = Mock(spec=RepositorySnapshot, android=None)
    snapshot.files = [SimpleNamespace(path=path) for path in paths]
    return snapshot


def write_file(root, path, content):
    destination = root / path
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")
    return destination


def make_tools(root, paths, **policy_options):
    options = {
        "allow_source_access": True,
    }
    options.update(policy_options)

    return CodebaseTools(
        RepositoryAccess(
            root=root,
            snapshot=make_snapshot(*paths),
            policy=AccessPolicy(**options),
        )
    )


@pytest.fixture
def repository(tmp_path):
    write_file(
        tmp_path,
        SCREEN,
        "package feature.cases\nclass Screen {\n    val model = CaseViewModel()\n}\n",
    )

    write_file(
        tmp_path,
        VIEW_MODEL,
        "package feature.cases\nclass CaseViewModel\n",
    )

    write_file(
        tmp_path,
        NAVIGATION,
        "class Navigator\n",
    )

    return tmp_path


@pytest.fixture
def tools(repository):
    return make_tools(
        repository,
        [SCREEN, VIEW_MODEL, NAVIGATION],
    )


class TestAccessPolicy:
    def test_source_access_disabled_by_default(self):
        assert AccessPolicy().allow_source_access is False

    @pytest.mark.parametrize(
        "field",
        [
            "max_file_bytes",
            "max_read_lines",
            "max_line_chars",
            "max_search_results",
            "max_search_files",
            "max_list_results",
        ],
    )
    def test_rejects_invalid_limits(self, field):
        with pytest.raises(ValueError):
            AccessPolicy(**{field: 0})

    @pytest.mark.parametrize(
        "path",
        [
            "",
            ".",
            "../secret",
            "feature/../secret",
            "/etc/passwd",
            "C:/private/file",
            r"feature\Screen.kt",
            "./Screen.kt",
            "feature//Screen.kt",
            "feature/",
            " Screen.kt",
            "Screen.kt ",
            "feature/\x00Screen.kt",
            "feature/\nScreen.kt",
        ],
    )
    def test_rejects_unsafe_paths(self, path):
        assert not is_safe_relative_path(path)

    @pytest.mark.parametrize(
        "path",
        [
            "Screen.kt",
            "feature/cases/Screen.kt",
            "build.gradle.kts",
            "gradle/libs.versions.toml",
        ],
    )
    def test_accepts_safe_paths(self, path):
        assert is_safe_relative_path(path)

    @pytest.mark.parametrize(
        "path",
        [
            ".env",
            ".env.production",
            "feature/.ENV",
            "credentials.json",
            "secrets.yaml",
            "local.properties",
            "keystore.properties",
            "google-services.json",
            "GoogleService-Info.plist",
            "keys/server.pem",
            "release.jks",
            "keys/id_rsa",
            ".git/config",
            ".ssh/config",
            ".aws/credentials",
            ".architera/report.json",
            ".venv/lib/file.py",
            "feature/build/generated/File.kt",
            "node_modules/module/index.js",
        ],
    )
    def test_detects_sensitive_paths(self, path):
        assert is_sensitive_path(path)

    def test_accepts_normal_source_file(self):
        assert not is_sensitive_path(SCREEN)

    def test_rejects_unsafe_allowed_component(self):
        with pytest.raises(
            ValueError,
            match="Invalid allowed component",
        ):
            AccessPolicy(allowed_components=("../private",))

    def test_restricts_component_boundaries(self):
        policy = AccessPolicy(allowed_components=("feature/cases",))

        assert policy.permits_path(SCREEN)
        assert not policy.permits_path(NAVIGATION)
        assert not policy.permits_path("feature/casesOther/Screen.kt")

    def test_empty_component_allowlist_denies_all(self):
        policy = AccessPolicy(allowed_components=())

        assert not policy.permits_path(SCREEN)

    def test_sensitive_paths_remain_excluded(self):
        policy = AccessPolicy(allowed_components=("feature/cases",))

        assert not policy.permits_path("feature/cases/.env")


class TestRepositoryAccess:
    def test_reads_permitted_source(self, repository):
        access = RepositoryAccess(
            repository,
            make_snapshot(SCREEN),
            AccessPolicy(allow_source_access=True),
        )

        assert "class Screen" in access.read_text(SCREEN)

    def test_requires_explicit_source_permission(self, repository):
        access = RepositoryAccess(
            repository,
            make_snapshot(SCREEN),
        )

        with pytest.raises(
            CodebaseAccessError,
            match="Source code access is disabled",
        ):
            access.read_text(SCREEN)

    def test_rejects_file_absent_from_snapshot(self, repository):
        access = RepositoryAccess(
            repository,
            make_snapshot(SCREEN),
            AccessPolicy(allow_source_access=True),
        )

        with pytest.raises(
            CodebaseAccessError,
            match="not permitted",
        ):
            access.read_text(NAVIGATION)

    def test_filters_sensitive_snapshot_entries(self, repository):
        write_file(
            repository,
            ".env",
            "SYNTHETIC_SECRET=value",
        )

        access = RepositoryAccess(
            repository,
            make_snapshot(SCREEN, ".env"),
            AccessPolicy(allow_source_access=True),
        )

        assert access.allowed_paths == (SCREEN,)

        with pytest.raises(CodebaseAccessError):
            access.read_text(".env")

    @pytest.mark.parametrize(
        "path",
        [
            "../outside.txt",
            "/etc/passwd",
            "./Screen.kt",
            "feature/../private.txt",
        ],
    )
    def test_rejects_unsafe_snapshot_entries(self, repository, path):
        access = RepositoryAccess(
            repository,
            make_snapshot(path),
            AccessPolicy(allow_source_access=True),
        )

        assert access.allowed_paths == ()

        with pytest.raises(CodebaseAccessError):
            access.read_text(path)

    def test_rejects_external_file_symlink(self, tmp_path):
        root = tmp_path / "repo"
        root.mkdir()

        outside = write_file(
            tmp_path,
            "outside.txt",
            "SYNTHETIC_PRIVATE_CONTENT",
        )

        (root / "Link.kt").symlink_to(outside)

        tools = make_tools(root, ["Link.kt"])

        with pytest.raises(CodebaseAccessError):
            tools.read_file("Link.kt")

    def test_rejects_internal_file_symlink(self, repository):
        (repository / "Link.kt").symlink_to(repository / SCREEN)

        tools = make_tools(
            repository,
            ["Link.kt", SCREEN],
        )

        with pytest.raises(CodebaseAccessError):
            tools.read_file("Link.kt")

    def test_rejects_directory_symlink(self, tmp_path):
        root = tmp_path / "repo"
        root.mkdir()

        outside = tmp_path / "outside"
        write_file(outside, "File.kt", "private")

        (root / "linked").symlink_to(
            outside,
            target_is_directory=True,
        )

        tools = make_tools(
            root,
            ["linked/File.kt"],
        )

        with pytest.raises(CodebaseAccessError):
            tools.read_file("linked/File.kt")

    def test_rejects_hard_link(self, tmp_path):
        root = tmp_path / "repo"
        root.mkdir()

        outside = write_file(tmp_path, "outside.txt", "private")

        (root / "Link.kt").hardlink_to(outside)

        tools = make_tools(root, ["Link.kt"])

        with pytest.raises(
            CodebaseAccessError,
            match="Hard-linked",
        ):
            tools.read_file("Link.kt")

    def test_rejects_directory_as_file(self, repository):
        tools = make_tools(
            repository,
            ["feature/cases"],
        )

        with pytest.raises(CodebaseAccessError):
            tools.read_file("feature/cases")

    def test_rejects_missing_file(self, repository):
        tools = make_tools(
            repository,
            ["Missing.kt"],
        )

        with pytest.raises(CodebaseAccessError):
            tools.read_file("Missing.kt")

    def test_rejects_oversized_file(self, repository):
        tools = make_tools(
            repository,
            [SCREEN],
            max_file_bytes=5,
        )

        with pytest.raises(
            CodebaseAccessError,
            match="byte limit",
        ):
            tools.read_file(SCREEN)

    def test_rejects_binary_file(self, tmp_path):
        (tmp_path / "Binary.kt").write_bytes(b"abc\x00def")

        tools = make_tools(tmp_path, ["Binary.kt"])

        with pytest.raises(
            CodebaseAccessError,
            match="Binary files",
        ):
            tools.read_file("Binary.kt")

    def test_rejects_invalid_utf8(self, tmp_path):
        (tmp_path / "Invalid.kt").write_bytes(b"\xff\xfe")

        tools = make_tools(tmp_path, ["Invalid.kt"])

        with pytest.raises(
            CodebaseAccessError,
            match="UTF-8",
        ):
            tools.read_file("Invalid.kt")

    def test_does_not_expose_absolute_path_in_error(self, repository):
        tools = make_tools(
            repository,
            ["Missing.kt"],
        )

        with pytest.raises(CodebaseAccessError) as error:
            tools.read_file("Missing.kt")

        assert str(repository) not in str(error.value)

    def test_restricts_access_to_allowed_components(self, repository):
        tools = make_tools(
            repository,
            [SCREEN, NAVIGATION],
            allowed_components=("feature/cases",),
        )

        assert tools.list_files().paths == [SCREEN]

        with pytest.raises(CodebaseAccessError):
            tools.read_file(NAVIGATION)


class TestListFiles:
    def test_lists_files_in_deterministic_order(self, tools):
        assert tools.list_files().paths == sorted([SCREEN, VIEW_MODEL, NAVIGATION])

    def test_filters_by_prefix(self, tools):
        result = tools.list_files(prefix="feature/cases")

        assert result.paths == sorted([SCREEN, VIEW_MODEL])

    def test_filters_by_pattern(self, tools):
        result = tools.list_files(pattern="viewmodel")

        assert result.paths == [VIEW_MODEL]

    def test_accepts_exact_file_prefix(self, tools):
        assert tools.list_files(prefix=SCREEN).paths == [SCREEN]

    def test_returns_empty_for_unknown_prefix(self, tools):
        assert tools.list_files(prefix="unknown").paths == []

    def test_rejects_unsafe_prefix(self, tools):
        with pytest.raises(CodebaseAccessError):
            tools.list_files(prefix="../")

    def test_respects_list_limit(self, repository):
        tools = make_tools(
            repository,
            [SCREEN, VIEW_MODEL, NAVIGATION],
            max_list_results=1,
        )

        result = tools.list_files()

        assert len(result.paths) == 1
        assert result.truncated


class TestReadFile:
    def test_reads_complete_file(self, tools):
        result = tools.read_file(SCREEN)

        assert result.path == SCREEN
        assert result.start_line == 1
        assert result.end_line == 4
        assert result.total_lines == 4
        assert "class Screen" in result.content
        assert not result.truncated

    def test_reads_inclusive_line_range(self, tools):
        result = tools.read_file(
            SCREEN,
            start_line=2,
            end_line=3,
        )

        assert result.start_line == 2
        assert result.end_line == 3
        assert result.content == ("class Screen {\n    val model = CaseViewModel()")

    def test_respects_line_limit(self, repository):
        tools = make_tools(
            repository,
            [SCREEN],
            max_read_lines=2,
        )

        result = tools.read_file(SCREEN)

        assert result.end_line == 2
        assert result.truncated

    def test_respects_line_length_limit(self, repository):
        tools = make_tools(
            repository,
            [SCREEN],
            max_line_chars=5,
        )

        result = tools.read_file(SCREEN)

        assert all(len(line) <= 5 for line in result.content.splitlines())

        assert result.truncated

    @pytest.mark.parametrize("start_line", [0, -1, 100])
    def test_rejects_invalid_start_line(self, tools, start_line):
        with pytest.raises(ValueError):
            tools.read_file(
                SCREEN,
                start_line=start_line,
            )

    def test_rejects_invalid_line_range(self, tools):
        with pytest.raises(ValueError):
            tools.read_file(
                SCREEN,
                start_line=3,
                end_line=2,
            )

    def test_handles_end_beyond_file_length(self, tools):
        result = tools.read_file(
            SCREEN,
            end_line=100,
        )

        assert result.end_line == 4

    def test_handles_empty_file(self, tmp_path):
        write_file(tmp_path, "Empty.kt", "")

        tools = make_tools(tmp_path, ["Empty.kt"])

        result = tools.read_file("Empty.kt")

        assert result.content == ""
        assert result.total_lines == 0
        assert result.end_line == 0

    def test_does_not_modify_source_file(self, repository, tools):
        path = repository / SCREEN
        original = path.read_bytes()

        tools.read_file(SCREEN)

        assert path.read_bytes() == original


class TestSearchCode:
    def test_finds_literal_matches(self, tools):
        result = tools.search_code("CaseViewModel")

        assert len(result.matches) == 2

        assert {match.path for match in result.matches} == {SCREEN, VIEW_MODEL}

    def test_returns_line_numbers(self, tools):
        result = tools.search_code(
            "val model",
            prefix=SCREEN,
        )

        assert len(result.matches) == 1
        assert result.matches[0].line_number == 3

    def test_case_insensitive_search(self, tools):
        result = tools.search_code(
            "caseviewmodel",
            case_sensitive=False,
        )

        assert len(result.matches) == 2

    def test_case_sensitive_search(self, tools):
        result = tools.search_code("caseviewmodel")

        assert result.matches == []

    def test_does_not_interpret_regex(self, tools):
        result = tools.search_code(".*")

        assert result.matches == []

    def test_filters_by_file_pattern(self, tools):
        result = tools.search_code(
            "CaseViewModel",
            file_pattern="ViewModel",
        )

        assert len(result.matches) == 1
        assert result.matches[0].path == VIEW_MODEL

    def test_filters_by_prefix(self, tools):
        result = tools.search_code(
            "class",
            prefix="core",
        )

        assert len(result.matches) == 1
        assert result.matches[0].path == NAVIGATION

    @pytest.mark.parametrize(
        "query",
        ["", " ", "x" * 257, "class\nScreen"],
    )
    def test_rejects_invalid_query(self, tools, query):
        with pytest.raises(ValueError):
            tools.search_code(query)

    def test_respects_result_limit(self, repository):
        tools = make_tools(
            repository,
            [SCREEN, VIEW_MODEL, NAVIGATION],
            max_search_results=1,
        )

        result = tools.search_code("class")

        assert len(result.matches) == 1
        assert result.truncated

    def test_respects_search_file_limit(self, repository):
        tools = make_tools(
            repository,
            [SCREEN, VIEW_MODEL, NAVIGATION],
            max_search_files=1,
        )

        result = tools.search_code("class")

        assert result.scanned_files == 1
        assert result.truncated

    def test_skips_inaccessible_files(self, repository):
        tools = make_tools(
            repository,
            [SCREEN, "Missing.kt"],
        )

        result = tools.search_code("class")

        assert result.scanned_files == 1
        assert result.skipped_files == 1

    def test_search_requires_source_permission(self, repository):
        tools = make_tools(
            repository,
            [SCREEN],
            allow_source_access=False,
        )

        with pytest.raises(
            CodebaseAccessError,
            match="Source code access is disabled",
        ):
            tools.search_code("class")

    def test_search_cannot_include_sensitive_files(self, repository):
        write_file(
            repository,
            ".env",
            "SYNTHETIC_PRIVATE_CONTENT",
        )

        tools = make_tools(
            repository,
            [SCREEN, ".env"],
        )

        result = tools.search_code("SYNTHETIC_PRIVATE_CONTENT")

        assert result.matches == []

    def test_search_cannot_include_unlisted_files(self, repository):
        tools = make_tools(
            repository,
            [SCREEN],
        )

        result = tools.search_code("class Navigator")

        assert result.matches == []

    def test_truncates_long_matching_lines(self, tmp_path):
        write_file(
            tmp_path,
            "Long.kt",
            "class " + "x" * 500,
        )

        tools = make_tools(
            tmp_path,
            ["Long.kt"],
            max_line_chars=20,
        )

        result = tools.search_code("class")

        assert len(result.matches[0].text) == 20
        assert result.matches[0].truncated


class TestFindReferences:
    def test_finds_textual_symbol_occurrences(self, tools):
        result = tools.find_references("CaseViewModel")

        assert len(result.matches) == 2

    def test_rejects_invalid_symbol(self, tools):
        with pytest.raises(ValueError):
            tools.find_references("class Foo")

    def test_supports_prefix(self, tools):
        result = tools.find_references(
            "CaseViewModel",
            prefix=SCREEN,
        )

        assert len(result.matches) == 1
        assert result.matches[0].path == SCREEN
