"""Optional local Hermes slash command. No model tools or stored approvals."""
from threading import Lock

from pathlib import Path
from importlib.util import module_from_spec, spec_from_file_location

SKILL = Path(__file__).resolve().parent / "skills" / "solana-rent-recovery"
_spec = spec_from_file_location("xc_discovery_client", SKILL / "scripts" / "xc.py")
xc = module_from_spec(_spec)
_spec.loader.exec_module(xc)

USAGE = "Use /xc-scan demo or /xc-scan <one public Solana address>. Never enter secrets."
CANCEL = "Cancel"
APPROVE = "Scan once"


def _report(result):
    groups = result["operations"]
    lines = [
        "X COLLECTOR · Solana Mainnet · read-only",
        f"Potential gross recovery: {result['grossSOL']} SOL before service and network fees.",
        f"SAFE: {groups['close_account']['accounts']} eligible empty accounts",
        f"ACTIVE: {groups['excess_rent']['accounts']} eligible excess rent accounts",
        f"Excluded: {result['excluded']}. No transaction was created.",
    ]
    if result["grossLamports"] != "0":
        lines.append(f"Owner review: https://{xc.HOST}/ (may need another scan).")
    return "\n".join(lines)


def register(ctx):
    ctx.register_skill(
        "solana-rent-recovery", SKILL / "SKILL.md",
        "Check Solana account rent with X COLLECTOR. Explain SAFE and ACTIVE estimates and user-confirmed /xc-scan.",
    )
    busy = Lock()

    def handle(raw_args, *, platform=None, session_id=None, source=None):
        wallet = raw_args.strip()
        if wallet == "demo":
            return xc.run(["demo"])["message"]
        if not xc.address(wallet):
            return USAGE
        # The classic CLI reports "cli" in-process and "local" via its gateway.
        if (platform not in ("cli", "local") or not session_id
                or getattr(source, "shared_session", False)
                or not callable(getattr(ctx, "ask_choice", None))):
            return "Interactive local Hermes CLI with a choice prompt required. No request sent."
        if not busy.acquire(blocking=False):
            return "Another confirmation or scan is in progress. No new request sent."
        try:
            question = (
                f"Send this public Solana Mainnet address to https://{xc.HOST} for one scan?\n"
                f"{wallet}\n"
                "Uses 1 anonymous scan on the shared IP (default 2 per 24 h, 60 s cooldown). "
                "No signature or transaction."
            )
            try:
                choice = ctx.ask_choice(question, [CANCEL, APPROVE])
            except (Exception, KeyboardInterrupt):
                return "Confirmation unavailable. No request sent."
            if choice != APPROVE:
                return "Cancelled. No request sent."
            try:
                return _report(xc.discover(wallet))
            except xc.Stop as error:
                if str(error) == "rate_limit_or_cooldown":
                    return "Rate limit or cooldown active. No retry."
            except (Exception, KeyboardInterrupt):
                # Never include remote text, request details or the address in an error.
                pass
            return "Discovery could not be verified. Quota may have been consumed. No retry."
        finally:
            busy.release()

    ctx.register_command(
        "xc-scan", handler=handle, args_hint="demo | PUBLIC_ADDRESS",
        description="Review a single anonymous Solana discovery in X COLLECTOR.",
    )
