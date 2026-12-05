from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from rich.console import Console
from rich.table import Table

from src.ai_analyzer import TriageReport, analyze_with_ai, render_markdown
from src.database import save_diagnosis
from src.extractor import extract_archive
from src.prefilter import extract_anomaly_snippets

console = Console()


def collect_archives(inputs: list[str], input_dir: str | None) -> list[Path]:
    found: list[Path] = []
    for item in inputs:
        p = Path(item)
        if p.is_file() and p.name.endswith(".tar.gz"):
            found.append(p)
        elif p.is_dir():
            found.extend(sorted(p.rglob("*.tar.gz")))

    if input_dir:
        d = Path(input_dir)
        if d.exists():
            found.extend(sorted(d.rglob("*.tar.gz")))

    return list(dict.fromkeys(found))


def process_single_archive(
    archive_path: Path,
    out_dir: Path,
    no_redact: bool = False,
    model_name: str | None = None,
    rack_node: str = "",
    persist_db: bool = True,
) -> tuple[TriageReport, int | None]:
    slug = archive_path.name[:-7] if archive_path.name.endswith(".tar.gz") else archive_path.stem
    report_dir = out_dir / slug
    report_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="gb200_extract_") as tmp_dir:
        extraction = extract_archive(archive_path, Path(tmp_dir))
        snippets = extract_anomaly_snippets(extraction.log_files, redact=not no_redact)
        report = analyze_with_ai(
            archive_name=archive_path.name,
            total_files=len(extraction.log_files),
            snippets=snippets,
            model_name=model_name,
        )
        report.diagnostic_artifacts = extraction.diagnostic_artifacts

    (report_dir / "report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    (report_dir / "report.md").write_text(render_markdown(report), encoding="utf-8")
    diag_id = save_diagnosis(report.model_dump(), rack_node=rack_node) if persist_db else None
    return report, diag_id


def main() -> None:
    parser = argparse.ArgumentParser(description="NVIDIA GB200 .tar.gz AI Log Analyzer")
    parser.add_argument("--archives", nargs="*", default=[], help="Satu atau beberapa path file .tar.gz")
    parser.add_argument("--input-dir", default=None, help="Folder berisi banyak file .tar.gz")
    parser.add_argument("--out-dir", default="outputs", help="Direktori output laporan")
    parser.add_argument("--no-redact", action="store_true", help="Nonaktifkan redaksi IP/MAC")
    parser.add_argument("--model", default=None, help="Override nama model Gemini (default: gemini-2.5-flash)")
    args = parser.parse_args()

    archives = collect_archives(args.archives, args.input_dir)
    if not archives:
        console.print("[yellow]Tidak ada file .tar.gz yang ditemukan untuk diproses.[/yellow]")
        return

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    summary_table = Table(title="Ringkasan Hasil Analisis Log GB200")
    summary_table.add_column("Arsip", style="cyan")
    summary_table.add_column("Severity", style="bold")
    summary_table.add_column("Subsistem")
    summary_table.add_column("Ringkasan")

    all_reports: list[TriageReport] = []
    for archive in archives:
        console.print(f"[bold blue]Memproses:[/bold blue] {archive}")
        rep, _ = process_single_archive(
            archive_path=archive,
            out_dir=out_dir,
            no_redact=args.no_redact,
            model_name=args.model,
        )
        all_reports.append(rep)
        summary_table.add_row(
            rep.archive_name,
            rep.severity,
            rep.primary_subsystem,
            rep.executive_summary[:80] + ("..." if len(rep.executive_summary) > 80 else ""),
        )

    index_lines = ["# Ringkasan Batch Triase Log GB200", ""]
    for rep in all_reports:
        slug = rep.archive_name[:-7] if rep.archive_name.endswith(".tar.gz") else rep.archive_name
        index_lines.append(
            f"- **{rep.archive_name}** (`{rep.severity}` | `{rep.primary_subsystem}`): "
            f"{rep.executive_summary} -> Lihat `{slug}/report.md`"
        )
    (out_dir / "BATCH_SUMMARY.md").write_text("\n".join(index_lines) + "\n", encoding="utf-8")

    console.print(summary_table)
    console.print(f"[green]Selesai! Laporan tersimpan di folder:[/green] {out_dir.resolve()}")


if __name__ == "__main__":
    main()
