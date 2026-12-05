from __future__ import annotations

import sys
from pathlib import Path

import pytest

from memory_sync.sync import sync_memories
import memory_sync.sync as sync_module


def write(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


def test_default_config_points_to_project_root() -> None:
    module_root = Path(sync_module.__file__).resolve().parents[2]
    assert sync_module.DEFAULT_CONFIG.parent == module_root
    assert sync_module.DEFAULT_CONFIG.name in {
        "memory_targets_windows.toml",
        "memory_targets_macos.toml",
        "memory_targets.toml",
    }
    assert sync_module.DEFAULT_CONFIG.is_absolute()
    assert sync_module.DEFAULT_CONFIG.exists()


def test_sync_creates_and_updates_targets(tmp_path: Path) -> None:
    source = write(tmp_path / "source.md", "核心内容")
    # 工具目录先存在，才允许部署（新语义：不存在则跳过，见后面的 test_skips_*）
    (tmp_path / "out").mkdir()
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"

[[targets]]
path = "out/a.md"
header = "# Header"

[[targets]]
path = "out/b.txt"
footer = "Footer"
""".strip(),
        encoding="utf-8",
    )

    results = sync_memories(config)

    a_text = (tmp_path / "out/a.md").read_text(encoding="utf-8")
    b_text = (tmp_path / "out/b.txt").read_text(encoding="utf-8")

    assert "# Header\n" in a_text
    assert "核心内容\n" in a_text
    assert "Footer\n" in b_text

    assert all(result.changed for result in results)
    assert all(not result.dry_run for result in results)
    assert not any(result.skipped for result in results)


def test_dry_run_keeps_original_content(tmp_path: Path) -> None:
    source = write(tmp_path / "source.md", "新的内容")
    target_path = write(tmp_path / "target.txt", "旧内容\n")
    config = tmp_path / "config.toml"
    config.write_text(
        f"""
source = "source.md"

[[targets]]
path = "{target_path.name}"
""".strip(),
        encoding="utf-8",
    )

    results = sync_memories(config, dry_run=True)

    preserved = target_path.read_text(encoding="utf-8")
    assert preserved == "旧内容\n"
    assert results[0].dry_run is True
    assert results[0].changed is True


def test_windows_style_path_translates_to_wsl(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sync_module, "RUNNING_ON_WINDOWS", False)
    monkeypatch.setattr(sync_module, "RUNNING_ON_WSL", True)

    source = write(tmp_path / "source.md", "内容")
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"

[[targets]]
path = "C:/Temp/wsl-test.txt"
""".strip(),
        encoding="utf-8",
    )

    results = sync_memories(config, dry_run=True)

    expected_path = Path("/mnt/c/Temp/wsl-test.txt")
    assert results[0].path == expected_path
    assert results[0].dry_run is True


def test_windows_style_path_keeps_native_on_windows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sync_module, "RUNNING_ON_WINDOWS", True)
    monkeypatch.setattr(sync_module, "RUNNING_ON_WSL", False)

    source = write(tmp_path / "source.md", "内容")
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"

[[targets]]
path = "C:/Temp/wsl-test.txt"
""".strip(),
        encoding="utf-8",
    )

    results = sync_memories(config, dry_run=True)

    expected_path = Path("C:/Temp/wsl-test.txt")
    assert results[0].path == expected_path
    assert results[0].dry_run is True


def test_wsl_unc_path_translates_to_local(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sync_module, "RUNNING_ON_WINDOWS", False)
    monkeypatch.setattr(sync_module, "RUNNING_ON_WSL", True)

    source = write(tmp_path / "source.md", "WSL")
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"

[[targets]]
path = "//wsl.localhost/Ubuntu/home/lenovo/claude.md"
""".strip(),
        encoding="utf-8",
    )

    results = sync_memories(config, dry_run=True)

    expected_path = Path("/home/lenovo/claude.md")
    assert results[0].path == expected_path
    assert results[0].dry_run is True


def test_wsl_unc_path_keeps_unc_on_windows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sync_module, "RUNNING_ON_WINDOWS", True)
    monkeypatch.setattr(sync_module, "RUNNING_ON_WSL", False)

    source = write(tmp_path / "source.md", "WSL")
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"

[[targets]]
path = "//wsl.localhost/Ubuntu/home/lenovo/claude.md"
""".strip(),
        encoding="utf-8",
    )

    results = sync_memories(config, dry_run=True)

    expected_path = Path("//wsl.localhost/Ubuntu/home/lenovo/claude.md")
    assert results[0].path == expected_path
    assert results[0].dry_run is True


def test_missing_source_raises(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "missing.md"

[[targets]]
path = "out.txt"
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(FileNotFoundError):
        sync_memories(config)


def test_skips_target_when_tool_dir_missing(tmp_path: Path) -> None:
    source = write(tmp_path / "source.md", "内容")
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"

[[targets]]
path = "absent_tool/AGENTS.md"
""".strip(),
        encoding="utf-8",
    )

    results = sync_memories(config)

    assert results[0].skipped is True
    assert results[0].changed is False
    assert results[0].created is False
    # 关键：不能替没装工具把目录建出来
    assert not (tmp_path / "absent_tool").exists()
    assert "[未部署]" in results[0].render_message()
    assert source.exists()


def test_tool_dir_allows_creating_nested_subdirs(tmp_path: Path) -> None:
    write(tmp_path / "source.md", "内容")
    (tmp_path / "tool").mkdir()
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"

[[targets]]
path = "tool/deep/nested/AGENTS.md"
tool_dir = "tool"
""".strip(),
        encoding="utf-8",
    )

    results = sync_memories(config)

    assert results[0].skipped is False
    assert results[0].created is True
    assert (tmp_path / "tool/deep/nested/AGENTS.md").read_text(encoding="utf-8") == "内容\n"


def test_explicit_tool_dir_missing_skips_nested_target(tmp_path: Path) -> None:
    write(tmp_path / "source.md", "内容")
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"

[[targets]]
path = "absent/deep/AGENTS.md"
tool_dir = "absent"
""".strip(),
        encoding="utf-8",
    )

    results = sync_memories(config)

    assert results[0].skipped is True
    assert not (tmp_path / "absent").exists()


def test_dry_run_reports_skip_without_creating_tool_dir(tmp_path: Path) -> None:
    write(tmp_path / "source.md", "内容")
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"

[[targets]]
path = "absent/AGENTS.md"
""".strip(),
        encoding="utf-8",
    )

    results = sync_memories(config, dry_run=True)

    assert results[0].skipped is True
    assert results[0].dry_run is True
    assert not (tmp_path / "absent").exists()


def test_tool_dir_resolved_relative_to_config(tmp_path: Path) -> None:
    write(tmp_path / "source.md", "内容")
    config_dir = tmp_path / "cfg"
    (config_dir / "tool").mkdir(parents=True)
    config = config_dir / "config.toml"
    config.write_text(
        """
source = "../source.md"

[[targets]]
path = "tool/AGENTS.md"
tool_dir = "tool"
""".strip(),
        encoding="utf-8",
    )

    results = sync_memories(config)

    assert results[0].skipped is False
    assert (config_dir / "tool/AGENTS.md").exists()


def test_tool_dir_must_be_string(tmp_path: Path) -> None:
    write(tmp_path / "source.md", "内容")
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"

[[targets]]
path = "out/AGENTS.md"
tool_dir = 123
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        sync_memories(config)


@pytest.mark.parametrize(
    "name",
    ["memory_targets_windows.toml", "memory_targets_macos.toml"],
)
def test_shipped_config_tool_dir_is_ancestor_of_path(name: str) -> None:
    """真实配置必须能被解析，且每个目标的 tool_dir 都是 path 的祖先（或其父目录）。

    非当前平台的配置里路径保持原样（如 macOS 上 `C:/...` 是相对路径），
    所以仅在当前平台上额外断言 tool_dir 为绝对路径。
    """
    project_root = Path(sync_module.__file__).resolve().parents[2]
    config = project_root / name
    _, _, targets, _, _ = sync_module._load_config(config)

    matches_platform = (
        name == "memory_targets_macos.toml" and sys.platform == "darwin"
    ) or (
        name == "memory_targets_windows.toml"
        and (sync_module.RUNNING_ON_WINDOWS or sync_module.RUNNING_ON_WSL)
    )

    assert targets, config
    for target in targets:
        if target.kind == "cdp":
            # GUI 型目标没有落盘路径，path 指向执行脚本，不参与「tool_dir 是 path 祖先」的约束
            continue
        assert target.tool_dir in target.path.parents, target.path
        if matches_platform:
            assert target.tool_dir.is_absolute(), target.path


def test_global_header_footer_merge_order(tmp_path: Path) -> None:
    source = write(tmp_path / "source.md", "正文")
    (tmp_path / "out").mkdir()
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"
header = "全局头"
footer = "全局脚"

[[targets]]
path = "out/a.md"
header = "目标头"
footer = "目标脚"

[[targets]]
path = "out/b.md"
""".strip(),
        encoding="utf-8",
    )

    results = sync_memories(config)

    a_text = (tmp_path / "out/a.md").read_text(encoding="utf-8")
    b_text = (tmp_path / "out/b.md").read_text(encoding="utf-8")

    # header 全局在前，footer 全局在后（全局内容贴文件两端），块之间留空行
    assert a_text == "全局头\n\n目标头\n\n正文\n\n目标脚\n\n全局脚\n"
    assert b_text == "全局头\n\n正文\n\n全局脚\n"
    assert all(not result.skipped for result in results)
    assert source.exists()


def test_global_header_footer_must_be_string(tmp_path: Path) -> None:
    write(tmp_path / "source.md", "内容")
    config = tmp_path / "config.toml"
    config.write_text(
        """
footer = 123

[[targets]]
path = "out/a.md"
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        sync_memories(config)


class _FakeRun:
    def __init__(self, stdout: bytes, returncode: int = 0, stderr: bytes = b"") -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode
        self.commands: list[list[str]] = []
        self.inputs: list[bytes] = []

    def __call__(self, command, **kwargs):  # noqa: ANN001
        self.commands.append(list(command))
        self.inputs.append(kwargs.get("input", b""))
        return self


def _cdp_config(tmp_path: Path, *, tool_dir: str = "tool", script: str = "fake.mjs") -> Path:
    write(tmp_path / "source.md", "正文")
    (tmp_path / "tool").mkdir(exist_ok=True)
    write(tmp_path / script, "")
    config = tmp_path / "config.toml"
    config.write_text(
        f"""
source = "source.md"

[[targets]]
type = "cdp"
label = "豆包"
tool_dir = "{tool_dir}"
script = "{script}"
""".strip(),
        encoding="utf-8",
    )
    return config


def test_cdp_target_pipes_composed_content(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _cdp_config(tmp_path)
    fake = _FakeRun(b'{"state":"ok","action":"write","changed":true}')
    monkeypatch.setattr(sync_module.subprocess, "run", fake)

    results = sync_memories(config)

    assert results[0].changed is True
    assert results[0].error is None
    assert fake.commands[0][0] == "node"
    assert "--json" in fake.commands[0]
    assert "--dry-run" not in fake.commands[0]
    assert fake.inputs[0].decode("utf-8") == "正文\n"
    assert "[写入] 豆包 已更新" in results[0].render_message()


def test_cdp_dry_run_passes_flag_without_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _cdp_config(tmp_path)
    fake = _FakeRun(b'{"state":"ok","action":"dry-run","changed":true}')
    monkeypatch.setattr(sync_module.subprocess, "run", fake)

    results = sync_memories(config, dry_run=True)

    assert "--dry-run" in fake.commands[0]
    assert results[0].changed is True
    assert "[dry-run] 豆包 将被更新" in results[0].render_message()


def test_cdp_reports_script_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _cdp_config(tmp_path)
    fake = _FakeRun(b'{"state":"error","detail":"CDP 9339 not reachable"}')
    monkeypatch.setattr(sync_module.subprocess, "run", fake)

    results = sync_memories(config)

    assert results[0].error == "CDP 9339 not reachable"
    assert results[0].changed is False
    assert "[失败] 豆包" in results[0].render_message()


def test_cdp_skips_when_tool_dir_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _cdp_config(tmp_path, tool_dir="absent")
    fake = _FakeRun(b'{"state":"ok","changed":true}')
    monkeypatch.setattr(sync_module.subprocess, "run", fake)

    results = sync_memories(config)

    assert results[0].skipped is True
    assert fake.commands == []
    assert "[未部署] 豆包" in results[0].render_message()


def test_cdp_requires_script_and_tool_dir(tmp_path: Path) -> None:
    write(tmp_path / "source.md", "正文")
    (tmp_path / "tool").mkdir()
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"

[[targets]]
type = "cdp"
tool_dir = "tool"
""".strip(),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        sync_memories(config)

    config.write_text(
        """
source = "source.md"

[[targets]]
type = "cdp"
script = "fake.mjs"
""".strip(),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        sync_memories(config)


def test_unknown_target_type_raises(tmp_path: Path) -> None:
    write(tmp_path / "source.md", "正文")
    config = tmp_path / "config.toml"
    config.write_text(
        """
source = "source.md"

[[targets]]
type = "http"
path = "out.md"
""".strip(),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        sync_memories(config)
