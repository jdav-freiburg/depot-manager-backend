from pathlib import Path
import subprocess
import tarfile
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.slow
def test_wheel_excludes_devtools(tmp_path: Path) -> None:
    subprocess.run(['uv', 'build', '--wheel', '-o', str(tmp_path)], cwd=ROOT, check=True)
    wheels = list(tmp_path.glob('*.whl'))
    assert len(wheels) == 1
    names = zipfile.ZipFile(wheels[0]).namelist()
    assert any(n.startswith('depot_server/auth/') for n in names)
    assert not any('depot_server/devtools' in n for n in names)


@pytest.mark.slow
def test_sdist_excludes_devtools(tmp_path: Path) -> None:
    subprocess.run(['uv', 'build', '--sdist', '-o', str(tmp_path)], cwd=ROOT, check=True)
    sdists = list(tmp_path.glob('*.tar.gz'))
    assert len(sdists) == 1
    with tarfile.open(sdists[0], 'r:gz') as tar:
        names = tar.getnames()
    assert any('src/depot_server/auth/' in n for n in names)
    assert not any('depot_server/devtools' in n for n in names)
