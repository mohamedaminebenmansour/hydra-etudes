"""Packaging (plan phase 7, docs/INSTALL_WINDOWS.md): Studio-only start, first-run example,
Three.js shipped with the Studio, Windows scripts."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from fastapi.testclient import TestClient

from hydra_etudes import launcher
from hydra_etudes.config import load_config
from hydra_etudes.projet.ouvrages import run_ouvrage
from hydra_etudes.projet.repository import ProjectRepository

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "studio" / "vendor" / "three@0.180.0"


def test_fresh_install_opens_an_example_project(tmp_path):
    root = tmp_path / "projects"
    pid = launcher.prepare(root)
    assert pid == load_config("projects")["first_run_example"] == "demo-reservoirs"
    assert launcher.prepare(root) is None  # second start: nothing added
    assert launcher.start_path(pid) == "/?projet=demo-reservoirs#/p-projet"
    assert launcher.start_path(None) == "/#/projets"
    p = ProjectRepository(root).load(pid)
    types = [o.data["type"].value for o in p.ouvrages]
    assert types == ["chateau_fut", "chateau_poteaux", "semi_enterre", "rect_enterre",
                     "bache_reprise", "brise_charge"]  # fmt: skip
    bc = p.ouvrage("brise-charge")
    assert bc.data["H_up_m"].value == 200.0 and bc.data["H_up_m"].origin == "demo"
    assert bc.data["t_r_s"].origin == "default"
    s = run_ouvrage(ProjectRepository(root), pid, "brise-charge")
    assert s.failed == [] and s.scene == "scene.json"


def test_no_command_starts_the_studio(monkeypatch):
    from hydra_etudes import __main__ as cli

    called = []
    monkeypatch.setattr(launcher, "main", lambda argv: called.append(argv) or 0)
    assert cli.main([]) == 0 and called == [[]]
    scripts = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert scripts["scripts"]["hydra-studio"] == "hydra_etudes.launcher:main"


def test_three_js_is_shipped_with_the_studio(tmp_path):
    from hydra_etudes.api import create_app

    index = (ROOT / "studio" / "index.html").read_text(encoding="utf-8")
    imports = re.search(r'<script type="importmap">(.*?)</script>', index, re.S).group(1)
    assert "http" not in imports
    for rel in ("build/three.module.min.js", "build/three.core.min.js",
                "examples/jsm/controls/OrbitControls.js",
                "examples/jsm/renderers/CSS2DRenderer.js"):  # fmt: skip
        assert (VENDOR / rel).is_file(), rel
    assert "MIT License" in (VENDOR / "LICENSE").read_text(encoding="utf-8")
    c = TestClient(create_app(out_root=tmp_path / "out", projects_root=tmp_path / "p"),
                   base_url="http://127.0.0.1")  # fmt: skip
    r = c.get("/vendor/three@0.180.0/build/three.module.min.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]


def test_windows_scripts():
    win = ROOT / "windows"
    for name in ("installer.bat", "hydra-studio.bat", "mettre-a-jour.bat"):
        data = (win / name).read_bytes()
        assert data.isascii(), name  # cmd.exe reads the file in the console code page
        assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b""), name
        assert b'cd /d "%~dp0.."' in data, name
    inst = (win / "installer.bat").read_text(encoding="ascii")
    assert "pip install -e ." in inst and r"windows\hydra-studio.bat" in inst
    assert "sys.version_info < (3, 11)" in inst
    start = (win / "hydra-studio.bat").read_text(encoding="ascii")
    assert "-m hydra_etudes.launcher" in start and "PYTHONUTF8=1" in start
