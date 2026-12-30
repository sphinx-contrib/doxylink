"""Incremental Sphinx builds using a small local Doxygen tag file."""
import pickle
import subprocess
import sys


def test_tag_file_change_updates_links_and_cache(tmp_path):
    src = tmp_path / "docs"
    src.mkdir()
    out = tmp_path / "html"
    doctrees = tmp_path / "doctrees"
    (src / "conf.py").write_text(
        "extensions = ['sphinxcontrib.doxylink']\n"
        "doxylink = {'api': ('project.tag', 'https://example.org/')}\n",
        encoding="utf-8",
    )
    (src / "index.rst").write_text("API\n===\n\n:api:`Gadget`\n", encoding="utf-8")
    tag = tmp_path / "project.tag"

    def build(filename):
        tag.write_text(
            '<tagfile><compound kind="class"><name>Gadget</name>'
            f'<filename>{filename}</filename></compound></tagfile>',
            encoding="utf-8",
        )
        subprocess.run(
            [sys.executable, "-m", "sphinx", "-W", "-b", "html", "-d", doctrees, src, out],
            cwd=tmp_path,
            check=True,
        )
        return (out / "index.html").read_text(encoding="utf-8")

    assert 'href="https://example.org/old.html"' in build("old.html")
    # No reStructuredText source changes between the two builds.
    assert 'href="https://example.org/new.html"' in build("new.html")
    with (doctrees / "environment.pickle").open("rb") as stream:
        env = pickle.load(stream)
    assert env.doxylink_cache["api"]["mapping"]["Gadget"].file == "new.html"
