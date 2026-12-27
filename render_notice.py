"""Run a local Blender PNG sequence and optionally send one WxPusher status."""

import argparse
from dataclasses import dataclass
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import signal
import ssl
import stat
import struct
import subprocess
import sys
import tempfile
import time
import zlib


MESSAGES = {
    0: "Blender 渲染结束，PNG 序列初检通过。",
    1: "Blender 渲染进程异常退出。",
    3: "Blender 渲染已结束，PNG 序列需要复查。",
    130: "Blender 渲染已取消。",
}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
IEND = b"\0\0\0\0IEND\xae\x42\x60\x82"
ENV_NAME = "WXPUSHER_SPT"


def looks_like_png(path):
    """Quick check only. Does not decode image data or check other chunks' CRCs."""
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size < 58:
            return False
        with path.open("rb") as stream:
            header = stream.read(33)
            if len(header) != 33 or header[:16] != PNG_SIGNATURE + b"\0\0\0\rIHDR":
                return False
            width, height = struct.unpack(">II", header[16:24])
            if not (width and height):
                return False
            if zlib.crc32(header[12:29]) != int.from_bytes(header[29:], "big"):
                return False
            stream.seek(-len(IEND), os.SEEK_END)
            return stream.read(len(IEND)) == IEND
    except OSError:
        return False


@dataclass(frozen=True)
class Result:
    code: int
    status: int
    found: int
    expected: int
    seconds: float
    suspect: tuple

    def message(self, details=False):
        body = MESSAGES[self.code]
        if details:
            body += f" PNG 初检 {self.found}/{self.expected} 帧，耗时 {self.seconds:.1f} 秒。"
        return body

    def report(self):
        print(self.message(True))
        print(f"进程状态 {self.status}")
        if self.suspect:
            numbers = ", ".join(str(n) for n in self.suspect)
            print(f"缺失或可疑帧号（最多列出 10 个） {numbers}")


def scan(out, frames):
    good = 0
    suspect = []
    for frame in frames:
        if looks_like_png(out / f"frame_{frame:04d}.png"):
            good += 1
        elif len(suspect) < 10:
            suspect.append(frame)

    return good, tuple(suspect)


def inspect_frames(out, frames, status, seconds):
    good, suspect = scan(out, frames)
    if status in (-signal.SIGINT, 130, 0xC000013A, -1073741510):
        code = 130
    elif status:
        code = 1
    elif good != len(frames):
        code = 3
    else:
        code = 0
    return Result(code, status, good, len(frames), seconds, suspect)


def accepted(obj):
    return (isinstance(obj, dict)
            and type(obj.get("code")) is int
            and obj["code"] == 1000
            and obj.get("success", True) is True)


def push(token, message):
    """One HTTPS POST. Do not forward credentials on redirects or echo responses."""
    body = json.dumps({"spt": token, "content": message, "contentType": 1}).encode()
    try:
        conn = http.client.HTTPSConnection(
            "wxpusher.zjiecode.com", timeout=6, context=ssl.create_default_context()
        )
        try:
            conn.request("POST", "/api/send/message/simple-push", body,
                         {"Content-Type": "application/json; charset=utf-8"})
            response = conn.getresponse()
            if response.status != 200:
                return False
            raw = response.read(65537)
            if len(raw) > 65536:
                return False
            result = json.loads(raw)
            if not accepted(result):
                return False
            rows = result.get("data")
            return isinstance(rows, list) and len(rows) == 1 and accepted(rows[0])
        finally:
            conn.close()
    except (OSError, ValueError, http.client.HTTPException, RecursionError):
        return False


def run_renderer(command):
    # The Blender console remains available locally. Never parse or forward its log.
    child_env = {key: value for key, value in os.environ.items() if key.upper() != ENV_NAME}
    with subprocess.Popen(command, env=child_env, stdin=subprocess.DEVNULL) as child:
        try:
            return child.wait()
        except KeyboardInterrupt:
            # Foreground Ctrl+C is normally delivered to Blender too.
            try:
                child.wait(timeout=10)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                child.kill()
                child.wait()
            return 130


def render(args, parser):
    if args.details and not args.send:
        parser.error("--details 仅与 --send 一起使用")
    token = None
    if args.send:
        token = os.environ.get(ENV_NAME, "")
        if not re.fullmatch(r"SPT_[A-Za-z0-9_-]{1,508}", token):
            parser.error("请先在当前终端安全设置 WXPUSHER_SPT")
    source = args.blend.expanduser().resolve()
    if source.suffix.lower() != ".blend" or not source.is_file():
        parser.error("请指定可信的本地 .blend 文件")
    if args.blender:
        binary = args.blender.expanduser()
        if not binary.is_absolute():
            parser.error("--blender 需要可信可执行文件的绝对路径")
    else:
        path = shutil.which("blender")
        if not path or Path(path).resolve().parent == Path.cwd().resolve():
            parser.error("请用 --blender 指定可信 Blender 程序的绝对路径")
        binary = Path(path).resolve()
    if not binary.is_file() or not os.access(binary, os.X_OK):
        parser.error("找不到可执行的 Blender")
    if os.name == "nt" and binary.suffix.lower() != ".exe":
        parser.error("请指定 blender.exe")

    out = args.out.expanduser().absolute()
    if "#" in str(out) or out.is_symlink() or not out.parent.is_dir():
        parser.error("请指定现有父目录下的新目录，路径中请勿包含 #")
    out = out.parent.resolve() / out.name
    if "#" in str(out):
        parser.error("实际输出路径中请勿包含 #")
    try:
        out.mkdir(mode=0o700)
    except OSError:
        parser.error("请指定尚不存在且有权创建的新目录，每次渲染使用独立目录")

    command = [
        str(binary), "--background", "--factory-startup", "--disable-autoexec",
        "--offline-mode", str(source), "-o", str(out / "frame_####"),
        "-F", "PNG", "-x", "1", "-s", str(args.start), "-e", str(args.end),
        "-j", "1", "-a",
    ]
    started = time.monotonic()
    try:
        status = run_renderer(command)
    except OSError:
        print("无法运行 Blender，请检查程序与文件权限。", file=sys.stderr)
        return 2
    result = inspect_frames(out, range(args.start, args.end + 1), status,
                            time.monotonic() - started)
    result.report()
    if token is None:
        print("仅本地检查，未发送。")
    elif push(token, result.message(args.details)):
        print("WxPusher 已受理，请在设备上确认是否收到。")
    else:
        print("未确认受理，不自动重试。", file=sys.stderr)
        return result.code or 4
    return result.code


def sample_png():
    """Construct one synthetic 1x1 RGB pixel without downloading assets."""
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return PNG_SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(
        b"\0\x2a\x81\xee"
    )) + IEND


def demo():
    frames = range(1, 25)
    print("离线演练 · 临时合成 PNG 与模拟耗时，不启动 Blender，不发送消息。")
    for label, count, skip, status, elapsed in (
        ("A", 24, None, 0, 96.0),
        ("B", 24, 13, 0, 91.5),
        ("C", 6, None, 130, 25.0),
    ):
        with tempfile.TemporaryDirectory() as tmp:
            for n in range(1, count + 1):
                if n != skip:
                    (Path(tmp) / f"frame_{n:04d}.png").write_bytes(sample_png())
            print(f"\n[{label}]")
            inspect_frames(Path(tmp), frames, status, elapsed).report()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("demo", help="用合成 PNG 离线演练")
    check = actions.add_parser("check", help="只读初检已有的 frame_####.png 序列",
                               allow_abbrev=False)
    check.add_argument("directory", type=Path, help="序列所在的目录")
    check.add_argument("--start", required=True, type=int, help="第一帧，正数")
    check.add_argument("--end", required=True, type=int, help="最后一帧，含本帧")
    run = actions.add_parser("render", help="用 Blender 4.2+ 渲染单视图 PNG 序列",
                             allow_abbrev=False)
    run.add_argument("blend", type=Path, help="可信的本地 .blend 文件")
    run.add_argument("--blender", type=Path, help="Blender 可执行文件绝对路径")
    run.add_argument("--out", required=True, type=Path, help="新建的输出目录")
    run.add_argument("--start", required=True, type=int, help="第一帧，正数")
    run.add_argument("--end", required=True, type=int, help="最后一帧，含本帧")
    run.add_argument("--send", action="store_true", help="通过 WXPUSHER_SPT 发送一次结果")
    run.add_argument("--details", action="store_true", help="另附初检帧数与渲染耗时")
    args = parser.parse_args(argv)
    try:
        if args.action == "demo":
            return demo()
        if not 1 <= args.start <= args.end <= 1048574:
            parser.error("帧号需满足 1 ≤ start ≤ end ≤ 1048574")
        if args.action == "check":
            directory = args.directory.expanduser()
            if not directory.is_dir():
                parser.error("请指定已存在的帧目录")
            frames = range(args.start, args.end + 1)
            good, suspect = scan(directory, frames)
            print(f"仅本地初检 {good}/{len(frames)} 帧，未启动渲染或发送消息。")
            if suspect:
                print("缺失或可疑帧号（最多列出 10 个）", ", ".join(map(str, suspect)))
                return 3
            return 0
        return render(args, parser)
    except (OSError, RuntimeError):
        print("本地文件或运行环境异常，请检查路径和权限。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
