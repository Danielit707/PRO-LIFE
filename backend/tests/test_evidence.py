import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from app.main import (
    EvidenceEndpointType,
    EvidenceImportRequest,
    EvidenceRecordInput,
    InterventionMode,
    import_evidence,
    list_public_evidence,
)


def valid_evidence(**overrides: object) -> dict[str, object]:
    record: dict[str, object] = {
        "endpoint_type": "epigenetic_clock_delta",
        "endpoint_name": "Horvath clock delta",
        "value": -1.2,
        "unit": "years",
        "assay": "DNA methylation array",
        "organism": "Homo sapiens",
        "tissue": "blood",
        "treatment": "candidate protein",
        "control": "vehicle",
        "timepoint": "day 14",
        "source_name": "GEO",
        "source_url": "https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE12345",
        "study_accession": "GSE12345",
        "source_accession": "GSM12345",
        "source_license": "CC BY 4.0",
        "source_retrieved_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
    }
    record.update(overrides)
    return record


class EvidenceInputTests(unittest.TestCase):
    def test_requires_endpoint_unit_and_provenance(self) -> None:
        with self.assertRaises(ValidationError):
            EvidenceRecordInput(endpoint_name="clock delta", value=1.0)

    def test_rejects_non_finite_measurements_and_negative_uncertainty(self) -> None:
        with self.assertRaises(ValidationError):
            EvidenceRecordInput(**valid_evidence(value=float("nan")))
        with self.assertRaises(ValidationError):
            EvidenceRecordInput(**valid_evidence(uncertainty=-0.1))

    def test_review_and_release_fields_cannot_be_set_on_import(self) -> None:
        with self.assertRaises(ValidationError):
            EvidenceRecordInput(
                **valid_evidence(review_status="released", dataset_version="public-1")
            )

    def test_intervention_mode_is_explicit_and_limited_to_supported_modes(self) -> None:
        record = EvidenceRecordInput(
            **valid_evidence(intervention_mode="genetic_perturbation")
        )
        self.assertEqual(record.intervention_mode, InterventionMode.GENETIC_PERTURBATION)
        with self.assertRaises(ValidationError):
            EvidenceRecordInput(**valid_evidence(intervention_mode="unclassified"))


class FakeSession:
    def __init__(self) -> None:
        self.rows = []
        self.closed = False
        self.rolled_back = False

    def add_all(self, rows) -> None:
        self.rows = rows
        for index, row in enumerate(rows, start=1):
            row.id = index

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        self.rolled_back = True

    def close(self) -> None:
        self.closed = True

    def query(self, _model):
        return FakeQuery()


class FakeQuery:
    def __init__(self) -> None:
        self.filters = []
        self.rows = []

    def filter(self, *conditions):
        self.filters.extend(conditions)
        return self

    def order_by(self, _ordering):
        return self

    def limit(self, _limit):
        return self

    def all(self):
        return self.rows


class EvidenceRouteTests(unittest.TestCase):
    def test_import_saves_records_as_drafts(self) -> None:
        session = FakeSession()
        request = EvidenceImportRequest(records=[valid_evidence()])

        with (
            patch("app.main.require_research_training_enabled"),
            patch("app.main.SessionLocal", return_value=session),
        ):
            result = import_evidence(request)

        self.assertEqual(result["imported"], 1)
        self.assertEqual(result["review_status"], "draft")
        self.assertEqual(session.rows[0].review_status, "draft")
        self.assertEqual(session.rows[0].endpoint_type, "epigenetic_clock_delta")
        self.assertEqual(session.rows[0].study_accession, "GSE12345")
        self.assertTrue(session.closed)

    def test_import_is_blocked_by_research_write_gate(self) -> None:
        request = EvidenceImportRequest(records=[valid_evidence()])

        with (
            patch(
                "app.main.require_research_training_enabled",
                side_effect=HTTPException(status_code=403),
            ),
            patch("app.main.SessionLocal") as session_factory,
        ):
            with self.assertRaises(HTTPException) as raised:
                import_evidence(request)

        self.assertEqual(raised.exception.status_code, 403)
        session_factory.assert_not_called()

    def test_public_evidence_query_filters_to_released_versioned_records(self) -> None:
        session = FakeSession()
        query = FakeQuery()
        session.query = lambda _model: query

        with patch("app.main.SessionLocal", return_value=session):
            result = list_public_evidence(
                endpoint_type=EvidenceEndpointType.BINDING_AFFINITY,
                protein_id="P12345",
                limit=10,
            )

        filters = [str(condition) for condition in query.filters]
        self.assertTrue(
            any(
                getattr(condition.left, "name", None) == "review_status"
                and getattr(condition.right, "value", None) == "released"
                for condition in query.filters
            )
        )
        self.assertTrue(any("dataset_version" in condition for condition in filters))
        self.assertTrue(any("released_at" in condition for condition in filters))
        self.assertTrue(any("endpoint_type" in condition for condition in filters))
        self.assertTrue(any("protein_id" in condition for condition in filters))
        self.assertEqual(result, {"records": [], "count": 0})
        self.assertTrue(session.closed)


if __name__ == "__main__":
    unittest.main()
