"""Prepare or submit draft marker-expression records from GEO GSE332751."""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

GEO_ACCESSION = "GSE332751"
GEO_SERIES_URL = f"https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc={GEO_ACCESSION}"
GEO_SOFT_URL = (
    "https://ftp.ncbi.nlm.nih.gov/geo/series/GSE332nnn/"
    f"{GEO_ACCESSION}/soft/{GEO_ACCESSION}_family.soft.gz"
)
GEO_TPM_URL = (
    "https://ftp.ncbi.nlm.nih.gov/geo/series/GSE332nnn/"
    f"{GEO_ACCESSION}/suppl/{GEO_ACCESSION}_expression_matrix_TPM.tsv.gz"
)
MARKERS = {
    "CDKN1A": "p21-associated transcript abundance",
    "CDKN2A": "CDKN2A locus transcript abundance (not isoform-specific)",
    "CDKN2B": "p15-associated transcript abundance",
    "IL6": "SASP-associated IL6 transcript abundance",
    "CXCL8": "SASP-associated CXCL8 transcript abundance",
}
LICENSE_NOTE = (
    "NCBI GEO public record; no separate data license stated; "
    "draft pending reuse review"
)
SAMPLE_TITLE_RE = re.compile(
    r"\bP(?P<passage>\d+)\s+biological replicate\s+(?P<replicate>\d+)\b",
    re.IGNORECASE,
)


class GeoImportError(ValueError):
    pass


def _download_gzip_text(url: str) -> str:
    request = Request(url, headers={"User-Agent": "PRO-LIFE evidence curation/1.0"})
    try:
        with urlopen(request, timeout=30) as response:
            compressed = response.read()
    except (HTTPError, URLError, TimeoutError) as exc:
        raise GeoImportError(f"Failed to download GEO source {url}: {exc}") from exc
    try:
        return gzip.decompress(compressed).decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise GeoImportError(f"GEO source is not a valid gzip UTF-8 file: {url}") from exc


def parse_sample_metadata(soft_text: str) -> dict[str, dict[str, str]]:
    samples: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    for line in soft_text.splitlines():
        if line.startswith("^SAMPLE = "):
            accession = line.partition(" = ")[2].strip()
            current = {"accession": accession}
            samples[accession] = current
            continue
        if line.startswith("!Sample_geo_accession = "):
            accession = line.partition(" = ")[2].strip()
            if current is None:
                current = {"accession": accession}
            current["accession"] = accession
            samples[accession] = current
        elif current is not None and line.startswith("!Sample_title = "):
            current["title"] = line.partition(" = ")[2].strip()
        elif current is not None and line.startswith("!Sample_characteristics_ch1 = "):
            key, separator, value = line.partition(" = ")[2].partition(":")
            if separator:
                current[key.strip().lower()] = value.strip()
        elif current is not None and line.startswith("!Sample_treatment_protocol_ch1 = "):
            current["treatment_protocol"] = line.partition(" = ")[2].strip()
        elif current is not None and line.startswith("!Sample_data_processing = "):
            value = line.partition(" = ")[2].strip()
            current["data_processing"] = "; ".join(
                item for item in (current.get("data_processing"), value) if item
            )

    if not samples:
        raise GeoImportError("GEO sample metadata contained no sample accessions.")
    return samples


def _sample_columns(
    headers: list[str], samples: dict[str, dict[str, str]]
) -> dict[str, dict[str, str]]:
    metadata_by_column: dict[str, dict[str, str]] = {}
    for accession, sample in samples.items():
        title_match = SAMPLE_TITLE_RE.search(sample.get("title", ""))
        if title_match is None:
            raise GeoImportError(
                f"Sample {accession} has an unexpected title: {sample.get('title', '')!r}"
            )
        column = f"P{title_match.group('passage')}_{title_match.group('replicate')}"
        if column in metadata_by_column:
            raise GeoImportError(f"Multiple GEO samples map to matrix column {column}.")
        metadata_by_column[column] = {
            **sample,
            "passage": title_match.group("passage"),
            "replicate": title_match.group("replicate"),
        }

    matrix_columns = set(headers[2:])
    if matrix_columns != set(metadata_by_column):
        missing_metadata = sorted(matrix_columns - set(metadata_by_column))
        missing_matrix = sorted(set(metadata_by_column) - matrix_columns)
        raise GeoImportError(
            "GEO sample metadata does not match the TPM matrix columns "
            f"(missing metadata={missing_metadata}, missing matrix={missing_matrix})."
        )
    return metadata_by_column


def build_evidence_records(
    soft_text: str,
    matrix_text: str,
    *,
    retrieved_at: datetime | None = None,
) -> list[dict[str, object]]:
    samples = parse_sample_metadata(soft_text)
    reader = csv.DictReader(io.StringIO(matrix_text), delimiter="\t")
    headers = reader.fieldnames
    if not headers or headers[:2] != ["gene_id", "gene_symbol"]:
        raise GeoImportError("Unexpected GSE332751 TPM matrix schema.")
    sample_columns = _sample_columns(headers, samples)

    marker_rows: dict[str, dict[str, str]] = {}
    for row in reader:
        symbol = (row.get("gene_symbol") or "").strip()
        if symbol not in MARKERS:
            continue
        if symbol in marker_rows:
            raise GeoImportError(f"TPM matrix contains duplicate marker symbol {symbol}.")
        marker_rows[symbol] = row
    missing_markers = sorted(set(MARKERS) - set(marker_rows))
    if missing_markers:
        raise GeoImportError(f"TPM matrix is missing required markers: {missing_markers}")

    timestamp = retrieved_at or datetime.now(timezone.utc)
    if timestamp.utcoffset() is None:
        raise GeoImportError("Retrieval timestamp must include a timezone.")
    records: list[dict[str, object]] = []
    for marker, description in MARKERS.items():
        row = marker_rows[marker]
        for column, sample in sample_columns.items():
            try:
                value = float(row[column])
            except (KeyError, ValueError) as exc:
                raise GeoImportError(
                    f"Invalid or missing TPM value for {marker} in {column}."
                ) from exc
            if not math.isfinite(value) or value < 0:
                raise GeoImportError(f"TPM value for {marker} in {column} is invalid.")

            passage = sample["passage"]
            records.append(
                {
                    "endpoint_type": "senescence_marker",
                    "endpoint_name": f"{marker} ({description})",
                    "value": value,
                    "unit": "TPM",
                    "organism": "Homo sapiens",
                    "tissue": sample.get("tissue"),
                    "cell_type": sample.get("cell type"),
                    "assay": "Bulk RNA-seq; processed gene-level TPM",
                    "protocol": (
                        "Reference-only replicative-senescence progression dataset; "
                        "not a protein-treatment or rejuvenation experiment. "
                        "TPM values are transcript abundance, not protein abundance. "
                        f"GEO treatment protocol: {sample.get('treatment_protocol', 'not supplied')}. "
                        f"Data processing: {sample.get('data_processing', 'see GEO record')}."
                    ),
                    "treatment": (
                        f"Serial passage, P{passage}; no external treatment"
                    ),
                    "control": "P2 baseline passage group; not a matched treatment control",
                    "timepoint": f"Passage {passage}",
                    "source_name": "NCBI Gene Expression Omnibus",
                    "source_url": GEO_SERIES_URL,
                    "study_accession": GEO_ACCESSION,
                    "source_accession": sample["accession"],
                    "source_license": LICENSE_NOTE,
                    "source_retrieved_at": timestamp.isoformat(),
                }
            )
    return records


def prepare_payload() -> dict[str, object]:
    soft_text = _download_gzip_text(GEO_SOFT_URL)
    matrix_text = _download_gzip_text(GEO_TPM_URL)
    return {
        "records": build_evidence_records(soft_text, matrix_text),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--submit",
        action="store_true",
        help="POST draft records to the backend (requires ENABLE_RESEARCH_TRAINING=true).",
    )
    parser.add_argument(
        "--api-url",
        default="http://localhost:8000/api/v1/evidence/import",
        help="Evidence import endpoint used with --submit.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Write the prepared draft payload to this path instead of stdout.",
    )
    arguments = parser.parse_args(argv)
    try:
        payload = prepare_payload()
        if arguments.submit:
            if arguments.output is not None:
                parser.error("--output cannot be combined with --submit.")
            request = Request(
                arguments.api_url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=30) as response:
                sys.stdout.write(response.read().decode("utf-8") + "\n")
        else:
            output = json.dumps(payload, indent=2) + "\n"
            if arguments.output is None:
                sys.stdout.write(output)
            else:
                arguments.output.write_text(output, encoding="utf-8")
                print(
                    f"Prepared {len(payload['records'])} draft evidence records "
                    f"at {arguments.output}."
                )
        return 0
    except (GeoImportError, HTTPError, URLError, TimeoutError) as exc:
        print(f"GEO evidence import failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
