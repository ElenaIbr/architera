"""Tests for deterministic scope candidate discovery."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from architera.models.snapshot import RepositorySnapshot
from architera.planning.discovery import (
    CandidateDiscovery,
    normalize,
    tokenize,
)


def make_snapshot(*paths: str) -> RepositorySnapshot:
    snapshot = Mock(spec=RepositorySnapshot)
    snapshot.files = [SimpleNamespace(path=path) for path in paths]
    return snapshot


class TestTokenization:
    @pytest.mark.parametrize(
        "value",
        [
            "Patient Cases",
            "PatientCases",
            "patient_cases",
            "patient-cases",
            "patient.cases",
        ],
    )
    def test_tokenizes_common_naming_conventions(self, value):
        assert tokenize(value) == {"patient", "cases"}

    def test_tokenizes_acronyms(self):
        assert tokenize("PatientCasesAPI") == {
            "patient",
            "cases",
            "api",
        }

    def test_tokenizes_repository_path(self):
        assert tokenize("feature/patient_cases/PatientCasesViewModel.kt") == {
            "feature",
            "patient",
            "cases",
            "view",
            "model",
            "kt",
        }

    def test_empty_input(self):
        assert tokenize("") == set()

    def test_separator_only_input(self):
        assert tokenize("---___...") == set()


class TestNormalization:
    @pytest.mark.parametrize(
        "value",
        [
            "Patient Cases",
            "PatientCases",
            "patient_cases",
            "patient-cases",
            "PATIENT_CASES",
            "patient.cases",
        ],
    )
    def test_normalizes_common_naming_conventions(self, value):
        assert normalize(value) == "patientcases"

    def test_empty_input(self):
        assert normalize("") == ""


class TestCandidateDiscovery:
    @pytest.fixture
    def discovery(self):
        return CandidateDiscovery()

    def test_discovers_relevant_files(self, discovery):
        snapshot = make_snapshot(
            "feature/patientcases/PatientCasesScreen.kt",
            "feature/patient_cases/Repository.kt",
            "core/network/PatientCasesApi.kt",
            "feature/auth/LoginScreen.kt",
        )

        candidates = discovery.discover(
            snapshot,
            focus="Patient Cases",
        )

        paths = {candidate.path for candidate in candidates}

        assert paths == {
            "feature/patientcases/PatientCasesScreen.kt",
            "feature/patient_cases/Repository.kt",
            "core/network/PatientCasesApi.kt",
        }

    def test_matches_compact_directory_names(self, discovery):
        snapshot = make_snapshot("feature/patientcases/Repository.kt")

        candidates = discovery.discover(
            snapshot,
            focus="Patient Cases",
        )

        assert len(candidates) == 1
        assert candidates[0].score >= 100

    def test_matches_partial_terms(self, discovery):
        snapshot = make_snapshot(
            "feature/patient/ProfileScreen.kt",
            "core/cases/CaseMapper.kt",
        )

        candidates = discovery.discover(
            snapshot,
            focus="Patient Cases",
        )

        assert len(candidates) == 2

        assert all(candidate.score > 0 for candidate in candidates)

    def test_returns_matched_terms(self, discovery):
        snapshot = make_snapshot("feature/PatientCasesScreen.kt")

        candidates = discovery.discover(
            snapshot,
            focus="Patient Cases",
        )

        assert candidates[0].matched_terms == (
            "cases",
            "patient",
        )

    def test_ranks_complete_matches_above_partial_matches(
        self,
        discovery,
    ):
        snapshot = make_snapshot(
            "feature/patient/ProfileScreen.kt",
            "feature/PatientCasesScreen.kt",
        )

        candidates = discovery.discover(
            snapshot,
            focus="Patient Cases",
        )

        assert candidates[0].path == ("feature/PatientCasesScreen.kt")

        assert candidates[0].score > candidates[1].score

    def test_sorts_equal_scores_by_path(self, discovery):
        snapshot = make_snapshot(
            "z/PatientCasesScreen.kt",
            "a/PatientCasesScreen.kt",
        )

        candidates = discovery.discover(
            snapshot,
            focus="Patient Cases",
        )

        assert candidates[0].score == candidates[1].score
        assert candidates[0].path.startswith("a/")
        assert candidates[1].path.startswith("z/")

    def test_respects_candidate_limit(self, discovery):
        snapshot = make_snapshot(
            "feature/PatientCasesScreen.kt",
            "feature/PatientCasesViewModel.kt",
            "feature/PatientCasesRepository.kt",
        )

        candidates = discovery.discover(
            snapshot,
            focus="Patient Cases",
            max_candidates=2,
        )

        assert len(candidates) == 2

    def test_returns_highest_ranked_candidates(self, discovery):
        snapshot = make_snapshot(
            "feature/patient/ProfileScreen.kt",
            "feature/PatientCasesScreen.kt",
        )

        candidates = discovery.discover(
            snapshot,
            focus="Patient Cases",
            max_candidates=1,
        )

        assert len(candidates) == 1
        assert candidates[0].path.endswith("PatientCasesScreen.kt")

    @pytest.mark.parametrize(
        "limit",
        [0, -1, -100],
    )
    def test_rejects_invalid_candidate_limit(
        self,
        discovery,
        limit,
    ):
        snapshot = make_snapshot("PatientCasesScreen.kt")

        with pytest.raises(
            ValueError,
            match="Maximum candidates must be positive",
        ):
            discovery.discover(
                snapshot,
                focus="Patient Cases",
                max_candidates=limit,
            )

    @pytest.mark.parametrize(
        "focus",
        ["", "   ", "---___"],
    )
    def test_returns_empty_for_invalid_focus(
        self,
        discovery,
        focus,
    ):
        snapshot = make_snapshot("PatientCasesScreen.kt")

        assert (
            discovery.discover(
                snapshot,
                focus=focus,
            )
            == []
        )

    def test_returns_empty_when_no_matches_exist(
        self,
        discovery,
    ):
        snapshot = make_snapshot(
            "feature/auth/LoginScreen.kt",
            "core/network/HttpClient.kt",
        )

        assert (
            discovery.discover(
                snapshot,
                focus="Patient Cases",
            )
            == []
        )

    def test_returns_empty_for_empty_repository(
        self,
        discovery,
    ):
        snapshot = make_snapshot()

        assert (
            discovery.discover(
                snapshot,
                focus="Patient Cases",
            )
            == []
        )

    def test_discovery_is_case_insensitive(self, discovery):
        snapshot = make_snapshot("feature/PATIENT_CASES/Screen.kt")

        lower = discovery.discover(
            snapshot,
            focus="patient cases",
        )

        upper = discovery.discover(
            snapshot,
            focus="PATIENT CASES",
        )

        assert lower == upper
        assert len(lower) == 1

    def test_discovery_is_deterministic(self, discovery):
        snapshot = make_snapshot(
            "feature/PatientCasesScreen.kt",
            "feature/PatientCasesRepository.kt",
            "core/network/PatientCasesApi.kt",
        )

        first = discovery.discover(
            snapshot,
            focus="Patient Cases",
        )

        second = discovery.discover(
            snapshot,
            focus="Patient Cases",
        )

        assert first == second

    def test_does_not_modify_snapshot(self, discovery):
        snapshot = make_snapshot(
            "feature/PatientCasesScreen.kt",
            "feature/auth/LoginScreen.kt",
        )

        original_paths = [file.path for file in snapshot.files]

        discovery.discover(
            snapshot,
            focus="Patient Cases",
        )

        assert [file.path for file in snapshot.files] == original_paths
