"""Prepare or submit draft GDF11/senescence marker records from GEO GSE287646."""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import math
import re
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

GEO_ACCESSION = "GSE287646"
GEO_SERIES_URL = f"https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc={GEO_ACCESSION}"
GEO_SOFT_URL = (
    "https://ftp.ncbi.nlm.nih.gov/geo/series/GSE287nnn/"
    f"{GEO_ACCESSION}/soft/{GEO_ACCESSION}_family.soft.gz"
)
GEO_COUNTS_URL = (
    "https://ftp.ncbi.nlm.nih.gov/geo/series/GSE287nnn/"
    f"{GEO_ACCESSION}/suppl/{GEO_ACCESSION}_featureCounts_table.txt.gz"
)
PUBLICATION_URL = "https://doi.org/10.1186/s13104-025-07262-8"
MARKERS = {
    "ENSG00000124762": ("CDKN1A", "p21-associated transcript abundance"),
    "ENSG00000147889": (
        "CDKN2A",
        "CDKN2A-locus transcript abundance (not isoform-specific)",
    ),
    "ENSG00000147883": ("CDKN2B", "p15-associated transcript abundance"),
    "ENSG00000136244": ("IL6", "SASP-associated IL6 transcript abundance"),
    "ENSG00000169429": ("CXCL8", "SASP-associated CXCL8 transcript abundance"),
}
SAMPLE_TITLE_RE = re.compile(
    r"MMC(?P<senescence>[+-])/GDF(?P<gdf11>[+-]),\s*rep(?P<replicate>\d+)",
    re.IGNORECASE,
)
LICENSE_NOTE = (
    "Associated article CC BY 4.0 (DOI 10.1186/s13104-025-07262-8); "
    "GEO record has no separate dataset license statement; draft pending review"
)


class GeoImportError(ValueError):
    pass


def _download_gzip_text(url: str) -> str:
    request = Request(url, headers={"User-Agent": "PRO-LIFE evidence curation/1.0"})
    try:
        with urlopen(request, timeout=60) as response:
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
        elif current is not None and line.startswith("!Sample_description = "):
            description = line.partition(" = ")[2].strip()
            if description.lower().startswith("library name:"):
                current["library_name"] = description.partition(":")[2].strip()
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


def _median_ratio_size_factors(
    rows: list[dict[str, str]], sample_columns: list[str]
) -> dict[str, float]:
    ratios: dict[str, list[float]] = {column: [] for column in sample_columns}
    for row in rows:
        try:
            counts = {column: int(row[column]) for column in sample_columns}
        except (KeyError, ValueError) as exc:
            raise GeoImportError("FeatureCounts matrix has invalid count values.") from exc
        if any(value < 0 for value in counts.values()):
            raise GeoImportError("FeatureCounts matrix cannot contain negative counts.")
        if any(value == 0 for value in counts.values()):
            continue

        geometric_mean = math.exp(
            sum(math.log(value) for value in counts.values()) / len(counts)
        )
        for column, value in counts.items():
            ratios[column].append(value / geometric_mean)

    if any(not values for values in ratios.values()):
        raise GeoImportError("Could not estimate a size factor for every sample.")
    size_factors = {column: statistics.median(values) for column, values in ratios.items()}
    geometric_mean_factor = math.exp(
        sum(math.log(value) for value in size_factors.values()) / len(size_factors)
    )
    return {
        column: value / geometric_mean_factor
        for column, value in size_factors.items()
    }


def _parse_sample_groups(
    headers: list[str], samples: dict[str, dict[str, str]]
) -> dict[str, dict[str, str]]:
    sample_columns: dict[str, dict[str, str]] = {}
    for accession, sample in samples.items():
        match = SAMPLE_TITLE_RE.search(sample.get("title", ""))
        if match is None:
            raise GeoImportError(
                f"Sample {accession} has an unexpected title: {sample.get('title', '')!r}"
            )
        library_name = sample.get("library_name")
        if not library_name:
            raise GeoImportError(f"Sample {accession} is missing its matrix library name.")
        mmc = match.group("senescence")
        gdf = match.group("gdf11")
        expected_treatment = {
            ("-", "-"): "No treatment",
            ("-", "+"): "GDF11",
            ("+", "-"): "Mitomycin C senescence induction",
            ("+", "+"): "Mitomycin C senescence induction + GDF11",
        }[(mmc, gdf)]
        sample_columns[library_name] = {
            **sample,
            "accession": accession,
            "mmc_status": mmc,
            "gdf11_status": gdf,
            "replicate": match.group("replicate"),
            "expected_treatment": expected_treatment,
        }

    matrix_columns = set(headers[1:])
    if len(matrix_columns) != len(headers) - 1:
        raise GeoImportError("FeatureCounts matrix contains duplicate sample columns.")
    if len(sample_columns) != len(samples):
        raise GeoImportError("GEO sample metadata contains duplicate library names.")
    if len(matrix_columns) != 16 or len(sample_columns) != 16:
        raise GeoImportError(
            f"Expected 16 GSE287646 samples, found {len(matrix_columns)} matrix columns "
            f"and {len(sample_columns)} metadata records."
        )
    return sample_columns


def build_evidence_records(
    soft_text: str,
    counts_text: str,
    *,
    retrieved_at: datetime | None = None,
) -> list[dict[str, object]]:
    samples = parse_sample_metadata(soft_text)
    reader = csv.DictReader(io.StringIO(counts_text), delimiter="\t")
    headers = reader.fieldnames
    if not headers or headers[0] != "Geneid":
        raise GeoImportError("Unexpected GSE287646 featureCounts matrix schema.")
    sample_columns = _parse_sample_groups(headers, samples)
    if set(headers[1:]) != set(sample_columns):
        raise GeoImportError("GEO library names do not match count-matrix columns.")

    marker_rows: dict[str, dict[str, str]] = {}
    size_factor_rows: list[dict[str, str]] = []
    for row in reader:
        gene_id = (row.get("Geneid") or "").split(".", 1)[0]
        if gene_id in MARKERS:
            if gene_id in marker_rows:
                raise GeoImportError(f"Count matrix contains duplicate gene ID {gene_id}.")
            marker_rows[gene_id] = row
        size_factor_rows.append(row)

    missing_markers = sorted(set(MARKERS) - set(marker_rows))
    if missing_markers:
        raise GeoImportError(f"Count matrix is missing required markers: {missing_markers}")
    size_factors = _median_ratio_size_factors(size_factor_rows, headers[1:])

    timestamp = retrieved_at or datetime.now(timezone.utc)
    if timestamp.utcoffset() is None:
        raise GeoImportError("Retrieval timestamp must include a timezone.")

    records: list[dict[str, object]] = []
    for gene_id, (symbol, description) in MARKERS.items():
        row = marker_rows[gene_id]
        for library_name, sample in sample_columns.items():
            try:
                raw_count = int(row[library_name])
            except (KeyError, ValueError) as exc:
                raise GeoImportError(
                    f"Invalid or missing count for {symbol} in {library_name}."
                ) from exc
            value = raw_count / size_factors[library_name]
            if raw_count < 0 or not math.isfinite(value):
                raise GeoImportError(
                    f"Invalid normalized count for {symbol} in {sample['accession']}."
                )

            mmc_status = sample["mmc_status"]
            gdf11_status = sample["gdf11_status"]
            gdf11_treated = gdf11_status == "+"
            senescent = mmc_status == "+"
            if gdf11_treated:
                control = (
                    "Mitomycin C senescence-induced, matched no-GDF11 group"
                    if senescent
                    else "Non-senescent, matched no-GDF11 group"
                )
                protein_id = "GDF11"
            else:
                control = (
                    "Non-senescent, no-GDF11 reference group"
                    if senescent
                    else "No-treatment, no-GDF11 reference group"
                )
                protein_id = None

            records.append(
                {
                    "protein_id": protein_id,
                    "intervention_mode": (
                        "administered_protein" if gdf11_treated else "control"
                    ),
                    "endpoint_type": "senescence_marker",
                    "endpoint_name": (
                        f"{symbol} ({description}; {gene_id}, GENCODE v38)"
                    ),
                    "value": value,
                    "unit": "median-ratio normalized counts",
                    "assay": "Bulk RNA-seq; featureCounts; median-ratio size-factor normalized",
                    "organism": "Homo sapiens",
                    "tissue": sample.get("tissue"),
                    "cell_type": sample.get("cell type"),
                    "protocol": (
                        "GSE287646 young/senescent mesenchymal stem cell factorial study. "
                        "Sample-level featureCounts were normalized with the DESeq2-style "
                        "median-of-ratios size-factor method (computed from this matrix); "
                        "this is not a DESeq2 differential-expression result or a "
                        "protein-level assay. GDF11 treatment is observational evidence "
                        "from one intervention protein and does not establish rejuvenation "
                        "or generalize to other proteins. "
                        f"GEO protocol: {sample.get('treatment_protocol', 'see GEO record')}. "
                        f"GEO processing: {sample.get('data_processing', 'see GEO record')}."
                    ),
                    "treatment": sample["expected_treatment"],
                    "control": control,
                    "timepoint": "10 days",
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
    counts_text = _download_gzip_text(GEO_COUNTS_URL)
    return {"records": build_evidence_records(soft_text, counts_text)}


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
            with urlopen(request, timeout=60) as response:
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
