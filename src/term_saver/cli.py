"""term-saver command line entry point."""

from __future__ import annotations

import argparse
import math
import sys

from . import __version__
from . import config as config_mod
from .animations import REGISTRY, describe


def _frame_rate(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from exc
    if not 1 <= number <= 240:
        raise argparse.ArgumentTypeError("must be between 1 and 240")
    return number


MIN_EVENT_SECONDS = 0.05
MAX_DURATION_SECONDS = 1_000_000.0
MAX_CONFIG_SECONDS = 7 * 86400.0


def _bounded_seconds(lo: float, hi: float, what: str):
    def parse(value: str) -> float:
        try:
            number = float(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"not a number: {value!r}") from exc
        if not math.isfinite(number) or not (lo <= number <= hi):
            raise argparse.ArgumentTypeError(f"must be a finite number between {lo:g} and {hi:g}")
        return number

    parse.__name__ = what
    return parse


def _dim_value(value: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a number: {value!r}") from exc
    if not math.isfinite(number) or not (0.0 <= number <= 1.0):
        raise argparse.ArgumentTypeError("must be a finite number between 0.0 and 1.0")
    return number


_duration_seconds = _bounded_seconds(MIN_EVENT_SECONDS, MAX_DURATION_SECONDS, "duration")
_animation_seconds = _bounded_seconds(MIN_EVENT_SECONDS, MAX_CONFIG_SECONDS, "animation-seconds")


def _animation_name(value: str) -> str:
    name = value.strip()
    if name != "random" and name not in REGISTRY:
        choices = ", ".join(["random", *REGISTRY])
        raise argparse.ArgumentTypeError(f"unknown animation {value!r} (choose from: {choices})")
    return name


def _print_animations() -> None:
    width = max(len(name) for name in REGISTRY)
    print('Available animations (use with --animation NAME, or "random"):')
    for name in REGISTRY:
        print(f"  {name:<{width}}  {describe(name)}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="term-saver",
        description="Terminal screensaver for GNOME Wayland and WSL with OLED burn-in protection.",
    )
    parser.add_argument("--version", action="version", version=f"term-saver {__version__}")
    parser.add_argument(
        "--list-animations",
        action="store_true",
        help="list the available animations with their descriptions and exit",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    daemon_parser = subparsers.add_parser(
        "daemon",
        help="watch user idle time and show the screensaver after idle_seconds (default command)",
        description="Watch user idle time via Mutter IdleMonitor or Windows GetLastInputInfo and show the screensaver when idle.",
    )
    daemon_parser.set_defaults(func=_cmd_daemon)

    show_parser = subparsers.add_parser(
        "show",
        help="force-run the screensaver UI now",
        description="Run the screensaver UI immediately, without waiting for idle time.",
    )
    show_parser.add_argument(
        "--animation",
        metavar="NAME",
        type=_animation_name,
        default=None,
        help='animation to run (or "random"; overrides config)',
    )
    show_parser.add_argument("--frame-rate", metavar="N", type=_frame_rate, default=None, help="frame rate (1-240)")
    show_parser.add_argument(
        "--duration",
        metavar="SECONDS",
        type=_duration_seconds,
        default=None,
        help="exit after this many seconds (0.05-1000000; testing aid)",
    )
    show_parser.add_argument(
        "--terminal",
        action="store_true",
        help="run directly inside the current terminal (no GTK/VTE required)",
    )
    show_parser.add_argument(
        "--backend",
        choices=("auto", "gtk", "wt", "wslg", "terminal"),
        default=None,
        help="display backend override (auto, gtk, wt, wslg, terminal)",
    )
    show_parser.set_defaults(func=_cmd_show)

    return parser


def build_animate_parser() -> argparse.ArgumentParser:
    """Internal worker parser, kept out of the public `--help` output."""
    parser = argparse.ArgumentParser(prog="term-saver _animate")
    parser.add_argument("--animation", type=_animation_name, default="random")
    parser.add_argument("--animations", default="")
    parser.add_argument("--exclude-animations", default="")
    parser.add_argument("--animation-seconds", type=_animation_seconds, default=45.0)
    parser.add_argument("--frame-rate", type=_frame_rate, default=30)
    parser.add_argument("--dim", type=_dim_value, default=0.0)
    parser.set_defaults(func=_cmd_animate)
    return parser


def _cmd_daemon(args: argparse.Namespace) -> int:
    try:
        cfg = config_mod.load_config()
    except config_mod.ConfigError as exc:
        print(f"term-saver: error: {exc}", file=sys.stderr)
        return 2
    from . import wsl

    if wsl.is_wsl():
        return wsl.run_wsl_daemon(cfg)
    from . import daemon

    return daemon.run_daemon(cfg)


def _cmd_show(args: argparse.Namespace) -> int:
    try:
        cfg = config_mod.load_config()
    except config_mod.ConfigError as exc:
        print(f"term-saver: error: {exc}", file=sys.stderr)
        return 2

    from . import wsl

    if args.terminal or args.backend == "terminal":
        from . import terminal_ui

        return terminal_ui.run(
            cfg,
            animation=args.animation,
            frame_rate=args.frame_rate,
            duration=args.duration,
        )

    if args.backend in ("wt", "wslg") or (args.backend in (None, "auto") and wsl.is_wsl()):
        return wsl.run_wsl_show(
            cfg,
            backend=args.backend,
            animation=args.animation,
            frame_rate=args.frame_rate,
            duration=args.duration,
        )

    try:
        from . import ui
    except (ImportError, ValueError) as exc:
        print(
            f"term-saver: error: GTK4/VTE backend unavailable ({exc}). "
            "Run 'term-saver show --terminal' to play directly in your terminal.",
            file=sys.stderr,
        )
        return 2
    return ui.run(
        cfg,
        animation=args.animation,
        frame_rate=args.frame_rate,
        duration=args.duration,
    )


def _cmd_animate(args: argparse.Namespace) -> int:
    from . import animate

    try:
        allow = config_mod.parse_name_list(args.animations)
        exclude = config_mod.parse_name_list(args.exclude_animations)
        if any(name not in REGISTRY for name in (*allow, *exclude)):
            return 2
        return animate.run_animate(
            animation=args.animation,
            animations=allow,
            exclude_animations=exclude,
            animation_seconds=args.animation_seconds,
            frame_rate=args.frame_rate,
            dim=args.dim,
        )
    except config_mod.ConfigError:
        return 2


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if not argv:
        argv = ["daemon"]
    if argv[0] == "_animate":
        parser = build_animate_parser()
        args = parser.parse_args(argv[1:])
        return args.func(args)
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list_animations:
        _print_animations()
        return 0
    if not hasattr(args, "func"):
        parser.print_help()
        return 2
    return args.func(args)
