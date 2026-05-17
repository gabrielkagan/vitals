"""CLI: `vitals <command>`."""
from __future__ import annotations

import click
from rich.console import Console
from rich.markdown import Markdown

from vitals.db import init_db, db_path

console = Console()


@click.group()
def main():
    """Vitals — a personal health data layer with a model-agnostic AI coach."""


@main.command("init")
def cmd_init():
    """Create the SQLite DB and tables."""
    path = init_db()
    console.print(f"[green]DB ready[/]: {path}")


@main.command("oura-auth")
def cmd_oura_auth():
    """One-time Oura OAuth flow. Opens browser, captures token."""
    from vitals.oura.auth import run_oauth_flow
    init_db()
    run_oauth_flow()


@main.command("sync")
@click.option("--source", type=click.Choice(["all", "oura", "renpho", "imessage"]), default="all")
@click.option("--lookback-days", type=int, default=90, show_default=True)
@click.option("--skip-hr", is_flag=True, help="Skip Oura intraday heart-rate pull")
def cmd_sync(source: str, lookback_days: int, skip_hr: bool):
    """Pull fresh data into the local DB."""
    init_db()
    if source in ("all", "oura"):
        from vitals.oura.sync import sync_all as oura_sync_all
        oura_sync_all(lookback_days=lookback_days, include_hr=not skip_hr)
    if source in ("all", "renpho"):
        try:
            from vitals.apple_health.renpho import sync_renpho
            sync_renpho()
        except Exception as e:
            console.print(f"[yellow]Renpho sync skipped[/]: {e}")
    if source in ("all", "imessage"):
        try:
            from vitals.imessage.sync import sync_imessages
            result = sync_imessages()
            console.print(f"[green]iMessage sync ok[/]: {result}")
        except Exception as e:
            console.print(f"[yellow]iMessage sync skipped[/]: {e}")


@main.command("briefing")
@click.option("--save/--no-save", default=True, help="Also write briefings/YYYY-MM-DD.md")
def cmd_briefing(save: bool):
    """Generate today's markdown briefing."""
    from vitals.analysis.briefing import build_briefing, save_briefing
    text = build_briefing()
    console.print(Markdown(text))
    if save:
        path = save_briefing(text)
        console.print(f"\n[dim]Saved to {path}[/]")


@main.command("status")
def cmd_status():
    """Show last-sync state for each source."""
    from vitals.db import connect
    with connect(readonly=True) as conn:
        rows = conn.execute(
            "SELECT source, last_synced_at, last_data_through, last_status, last_error "
            "FROM sync_state ORDER BY source"
        ).fetchall()
    console.print(f"[bold]DB:[/] {db_path()}")
    if not rows:
        console.print("[yellow]No syncs recorded yet. Run `vitals sync`.[/]")
        return
    for r in rows:
        status = "[green]ok[/]" if r["last_status"] == "ok" else f"[red]{r['last_status']}[/]"
        console.print(
            f"  {r['source']:<28} {status:<14} last_data_through={r['last_data_through']} "
            f"synced={r['last_synced_at']}"
        )
        if r["last_error"]:
            console.print(f"    [red]error:[/] {r['last_error']}")


if __name__ == "__main__":
    main()
