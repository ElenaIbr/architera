"""Tests for Android architecture analysis."""

from pathlib import Path

from architera.models.android.architecture import ModuleArchitectureMetrics
from architera.models.android.module import AndroidModule
from architera.models.file import FileInventoryEntry
from architera.scanners.android.architecture import (
    analyze_architecture_file,
    detect_layers,
    finalize_metrics,
    scan_architecture,
)
from architera.scanners.common.files import scan_files


def test_detect_layers() -> None:
    """Detect conventional architectural directory names."""
    layers = detect_layers("app/src/main/kotlin/com/example/domain/usecase/GetUser.kt")

    assert layers == {"domain", "usecase"}


def test_unknown_layers() -> None:
    """Ignore directories without architectural meaning."""
    layers = detect_layers("app/src/main/kotlin/com/example/utils/Helper.kt")

    assert layers == set()


def test_detect_view_model() -> None:
    """Detect ViewModel-related source files."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/ui/ChatViewModel.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = """
    import androidx.lifecycle.ViewModel

    class ChatViewModel : ViewModel()
    """

    metrics = ModuleArchitectureMetrics(module=":app")

    analyze_architecture_file(content, file, metrics)

    assert metrics.view_model_files == [file.path]


def test_detect_repository() -> None:
    """Detect repository declarations."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/data/ChatRepository.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = """
    interface ChatRepository {
        fun getMessages()
    }
    """

    metrics = ModuleArchitectureMetrics(module=":app")

    analyze_architecture_file(content, file, metrics)

    assert metrics.repository_files == [file.path]


def test_detect_use_case() -> None:
    """Detect use case declarations."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/domain/GetMessagesUseCase.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = "class GetMessagesUseCase"

    metrics = ModuleArchitectureMetrics(module=":app")

    analyze_architecture_file(content, file, metrics)

    assert metrics.use_case_files == [file.path]


def test_detect_interactor() -> None:
    """Recognize interactors as use case indicators."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/domain/ChatInteractor.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = "class ChatInteractor"

    metrics = ModuleArchitectureMetrics(module=":app")

    analyze_architecture_file(content, file, metrics)

    assert metrics.use_case_files == [file.path]


def test_detect_data_source() -> None:
    """Detect data source declarations."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/data/RemoteDataSource.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = "class RemoteDataSource"

    metrics = ModuleArchitectureMetrics(module=":app")

    analyze_architecture_file(content, file, metrics)

    assert metrics.data_source_files == [file.path]


def test_detect_mapper() -> None:
    """Detect mapper declarations."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/data/MessageMapper.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = "object MessageMapper"

    metrics = ModuleArchitectureMetrics(module=":app")

    analyze_architecture_file(content, file, metrics)

    assert metrics.mapper_files == [file.path]


def test_detect_domain_model() -> None:
    """Detect models located within the domain layer."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/domain/model/Message.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = "data class Message(val text: String)"

    metrics = ModuleArchitectureMetrics(module=":app")

    analyze_architecture_file(content, file, metrics)

    assert metrics.domain_model_files == [file.path]
    assert "domain" in metrics.detected_layers


def test_detect_hilt() -> None:
    """Detect Hilt dependency injection indicators."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/di/AppModule.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = """
    import dagger.hilt.InstallIn
    import dagger.hilt.components.SingletonComponent
    """

    metrics = ModuleArchitectureMetrics(module=":app")

    analyze_architecture_file(content, file, metrics)

    assert metrics.dependency_injection_files == [file.path]
    assert metrics.dependency_injection_frameworks == ["Hilt"]


def test_detect_koin() -> None:
    """Detect Koin dependency injection indicators."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/di/AppModule.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = "import org.koin.dsl.module"

    metrics = ModuleArchitectureMetrics(module=":app")

    analyze_architecture_file(content, file, metrics)

    assert metrics.dependency_injection_files == [file.path]
    assert metrics.dependency_injection_frameworks == ["Koin"]


def test_detect_dagger() -> None:
    """Detect Dagger dependency injection indicators."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/di/AppModule.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = "import dagger.Module"

    metrics = ModuleArchitectureMetrics(module=":app")

    analyze_architecture_file(content, file, metrics)

    assert metrics.dependency_injection_files == [file.path]
    assert metrics.dependency_injection_frameworks == ["Dagger"]


def test_detect_networking() -> None:
    """Detect Retrofit networking indicators."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/network/ApiService.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = "import retrofit2.http.GET"

    metrics = ModuleArchitectureMetrics(module=":app")

    analyze_architecture_file(content, file, metrics)

    assert metrics.network_files == [file.path]


def test_detect_database() -> None:
    """Detect Room persistence indicators."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/database/AppDatabase.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = "import androidx.room.RoomDatabase"

    metrics = ModuleArchitectureMetrics(module=":app")

    analyze_architecture_file(content, file, metrics)

    assert metrics.database_files == [file.path]


def test_finalize_metrics() -> None:
    """Deduplicate frameworks, layers, and collected evidence."""
    metrics = ModuleArchitectureMetrics(
        module=":app",
        repository_files=["Repository.kt"],
        network_files=["Repository.kt"],
        dependency_injection_files=["AppModule.kt"],
        dependency_injection_frameworks=["Hilt", "Hilt"],
        detected_layers=["domain", "data", "domain"],
    )

    result = finalize_metrics(metrics)

    assert result.dependency_injection_frameworks == ["Hilt"]
    assert result.detected_layers == ["data", "domain"]
    assert result.evidence == [
        "AppModule.kt",
        "Repository.kt",
    ]


def test_scan_architecture(tmp_path: Path) -> None:
    """Collect architectural indicators and exclude test sources."""
    app = tmp_path / "app"
    source_dir = app / "src/main/kotlin/domain"
    source_dir.mkdir(parents=True)

    (source_dir / "GetMessagesUseCase.kt").write_text(
        "class GetMessagesUseCase",
        encoding="utf-8",
    )

    data_dir = app / "src/main/kotlin/data"
    data_dir.mkdir(parents=True)

    (data_dir / "ChatRepository.kt").write_text(
        "interface ChatRepository",
        encoding="utf-8",
    )

    test_dir = app / "src/test/kotlin"
    test_dir.mkdir(parents=True)

    (test_dir / "FakeRepository.kt").write_text(
        "class FakeRepository",
        encoding="utf-8",
    )

    module = AndroidModule(
        name=":app",
        path="app",
    )

    warnings: list[str] = []
    inventory = scan_files(tmp_path, warnings)

    snapshot = scan_architecture(tmp_path, [module], inventory, warnings)

    assert len(snapshot.modules) == 1

    metrics = snapshot.modules[0]

    assert metrics.module == ":app"

    assert metrics.use_case_files == ["app/src/main/kotlin/domain/GetMessagesUseCase.kt"]

    assert metrics.repository_files == ["app/src/main/kotlin/data/ChatRepository.kt"]

    assert metrics.detected_layers == ["data", "domain"]

    assert all("FakeRepository.kt" not in path for path in metrics.evidence)

    assert warnings == []
