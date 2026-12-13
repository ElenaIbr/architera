"""Data models for Android build configuration analysis."""

from pydantic import BaseModel, Field


class ModuleConfiguration(BaseModel):
    """Represents build configuration of a Gradle module."""

    module: str

    namespace: str | None = None

    min_sdk: int | None = None
    target_sdk: int | None = None
    compile_sdk: int | None = None

    java_version: str | None = None
    jvm_target: str | None = None

    build_types: list[str] = Field(default_factory=list)
    product_flavors: list[str] = Field(default_factory=list)

    build_features: dict[str, bool] = Field(default_factory=dict)

    evidence: list[str] = Field(default_factory=list)


class ConfigurationSnapshot(BaseModel):
    """Contains project-level and module-level build configuration."""

    gradle_version: str | None = None
    agp_version: str | None = None
    kotlin_version: str | None = None

    uses_version_catalog: bool = False
    version_catalog_files: list[str] = Field(default_factory=list)

    uses_build_src: bool = False
    uses_convention_plugins: bool | None = None

    modules: list[ModuleConfiguration] = Field(default_factory=list)

    evidence: list[str] = Field(default_factory=list)
