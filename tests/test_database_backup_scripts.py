from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import textwrap


ROOT = Path(__file__).resolve().parents[1]


def test_postgres_url_is_written_to_private_service_file(tmp_path: Path) -> None:
    env = os.environ | {
        "VC_BRAIN_TEST_DATABASE_URL": (
            "postgresql://backup%40user:p%40ss%20word@db.example:6543/vcbrain"
            "?sslmode=require&application_name=backup%20drill"
        ),
        "TMPDIR": str(tmp_path),
    }
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/create_pg_service_file.py"), "VC_BRAIN_TEST_DATABASE_URL"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    service_file = Path(result.stdout.strip())
    assert service_file.stat().st_mode & 0o077 == 0
    content = service_file.read_text(encoding="utf-8")
    assert "[vcbrain]" in content
    assert "user=backup@user" in content
    assert "password=p@ss word" in content
    assert "host=db.example" in content
    assert "port=6543" in content
    assert "sslmode=require" in content
    assert "application_name=backup drill" in content


def _command(path: Path, source: str) -> None:
    # Use the interpreter running pytest; minimal containers may not provide
    # a system Python at the hard-coded /usr/bin/python3 path.
    source = source.replace("#!/usr/bin/python3", f"#!{sys.executable}")
    path.write_text(textwrap.dedent(source), encoding="utf-8")
    path.chmod(0o755)


def _fake_commands(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _command(
        bin_dir / "pg_dump",
        """#!/usr/bin/python3
import sys
sys.stdout.buffer.write(b'custom-postgres-archive')
""",
    )
    _command(
        bin_dir / "gpg",
        """#!/usr/bin/python3
import sys
payload = sys.stdin.buffer.read()
if '--decrypt' in sys.argv:
    sys.stdout.buffer.write(b'custom-postgres-archive')
else:
    sys.stdout.buffer.write(b'encrypted:' + payload)
""",
    )
    _command(
        bin_dir / "pg_restore",
        """#!/usr/bin/python3
import os, sys
with open(os.environ['RESTORE_CALLS'], 'a', encoding='utf-8') as calls:
    calls.write(' '.join(sys.argv[1:]) + '\\n')
""",
    )
    _command(
        bin_dir / "psql",
        """#!/usr/bin/python3
import os, sys
query = next(arg.split('=', 1)[1] for arg in sys.argv if arg.startswith('--command='))
if 'current_database()' in query:
    print('restore_db')
elif 'vc_schema_migrations' in query:
    print(os.environ.get('FAKE_SCHEMA_COUNTS', '13:32:32'))
elif 'FROM pg_class' in query:
    print(os.environ.get('FAKE_PUBLIC_RELATIONS', '0'))
else:
    print('0')
""",
    )
    _command(
        bin_dir / "python3",
        """#!/usr/bin/python3
import os, sys
if sys.argv[1].endswith('create_pg_service_file.py'):
    os.execv(sys.executable, [sys.executable, os.environ['VC_BRAIN_TEST_SERVICE_HELPER'], sys.argv[2]])
with open(os.environ['RESTORE_CALLS'], 'a', encoding='utf-8') as calls:
    calls.write('MIGRATIONS ' + ' '.join(sys.argv[1:]) + '\\n')
""",
    )
    return bin_dir


def test_backup_writes_encrypted_custom_dump_and_checksum(tmp_path: Path) -> None:
    bin_dir = _fake_commands(tmp_path)
    output_dir = tmp_path / "backups"
    env = os.environ | {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "VC_BRAIN_BACKUP_DATABASE_URL": "postgresql://operator:secret@db.example/vcbrain",
        "VC_BRAIN_BACKUP_GPG_RECIPIENT": "operator@example.com",
        "VC_BRAIN_BACKUP_DIR": str(output_dir),
        "VC_BRAIN_TEST_SERVICE_HELPER": str(ROOT / "scripts/create_pg_service_file.py"),
        "TMPDIR": str(tmp_path),
    }

    result = subprocess.run(
        [str(ROOT / "scripts/backup_postgres.sh")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    archive, = output_dir.glob("*.dump.gpg")
    assert archive.read_bytes() == b"encrypted:custom-postgres-archive"
    assert archive.stat().st_mode & 0o077 == 0
    checksum = Path(f"{archive}.sha256").read_text(encoding="utf-8").split()
    assert checksum == [hashlib.sha256(archive.read_bytes()).hexdigest(), archive.name]


def test_restore_requires_explicitly_confirmed_empty_target(tmp_path: Path) -> None:
    bin_dir = _fake_commands(tmp_path)
    archive = tmp_path / "backup.dump.gpg"
    archive.write_bytes(b"encrypted:custom-postgres-archive")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    Path(f"{archive}.sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    calls = tmp_path / "restore-calls.txt"
    env = os.environ | {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "RESTORE_CALLS": str(calls),
        "VC_BRAIN_RESTORE_DATABASE_URL": "postgresql://operator:secret@db.example/restore_db",
        "VC_BRAIN_RESTORE_CONFIRM_EMPTY_TARGET": "wrong-db",
        "VC_BRAIN_RUNTIME_DB_ROLE": "vc_runtime",
        "VC_BRAIN_TEST_SERVICE_HELPER": str(ROOT / "scripts/create_pg_service_file.py"),
        "TMPDIR": str(tmp_path),
    }

    result = subprocess.run(
        [str(ROOT / "scripts/restore_postgres.sh"), str(archive)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "does not match" in result.stderr
    assert not calls.exists()


def test_restore_applies_verified_archive_only_to_empty_target(tmp_path: Path) -> None:
    bin_dir = _fake_commands(tmp_path)
    archive = tmp_path / "backup.dump.gpg"
    archive.write_bytes(b"encrypted:custom-postgres-archive")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    Path(f"{archive}.sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    calls = tmp_path / "restore-calls.txt"
    env = os.environ | {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "RESTORE_CALLS": str(calls),
        "VC_BRAIN_RESTORE_DATABASE_URL": "postgresql://operator:secret@db.example/restore_db",
        "VC_BRAIN_RESTORE_CONFIRM_EMPTY_TARGET": "restore_db",
        "VC_BRAIN_RUNTIME_DB_ROLE": "vc_runtime",
        "FAKE_SCHEMA_COUNTS": f"{len(list((ROOT / 'migrations' / 'postgres').glob('*.sql')))}:36:36",
        "VC_BRAIN_TEST_SERVICE_HELPER": str(ROOT / "scripts/create_pg_service_file.py"),
        "TMPDIR": str(tmp_path),
    }

    result = subprocess.run(
        [str(ROOT / "scripts/restore_postgres.sh"), str(archive)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    calls_text = calls.read_text(encoding="utf-8")
    assert "--single-transaction" in calls_text
    assert "--no-owner" in calls_text
    assert "MIGRATIONS " in calls_text and calls_text.rstrip().endswith("scripts/migrate_postgres.py")


def test_restore_rejects_modified_backup_before_connecting(tmp_path: Path) -> None:
    bin_dir = _fake_commands(tmp_path)
    archive = tmp_path / "backup.dump.gpg"
    archive.write_bytes(b"modified")
    Path(f"{archive}.sha256").write_text(f"{'0' * 64}  {archive.name}\n", encoding="utf-8")
    calls = tmp_path / "restore-calls.txt"
    env = os.environ | {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "RESTORE_CALLS": str(calls),
        "VC_BRAIN_RESTORE_DATABASE_URL": "postgresql://operator:secret@db.example/restore_db",
        "VC_BRAIN_RESTORE_CONFIRM_EMPTY_TARGET": "restore_db",
        "VC_BRAIN_RUNTIME_DB_ROLE": "vc_runtime",
        "VC_BRAIN_TEST_SERVICE_HELPER": str(ROOT / "scripts/create_pg_service_file.py"),
        "TMPDIR": str(tmp_path),
    }

    result = subprocess.run(
        [str(ROOT / "scripts/restore_postgres.sh"), str(archive)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "checksum" in result.stderr.lower()
    assert not calls.exists()


def test_restore_refuses_a_nonempty_database(tmp_path: Path) -> None:
    bin_dir = _fake_commands(tmp_path)
    archive = tmp_path / "backup.dump.gpg"
    archive.write_bytes(b"encrypted:custom-postgres-archive")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    Path(f"{archive}.sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    calls = tmp_path / "restore-calls.txt"
    env = os.environ | {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "RESTORE_CALLS": str(calls),
        "FAKE_PUBLIC_RELATIONS": "1",
        "VC_BRAIN_RESTORE_DATABASE_URL": "postgresql://operator:secret@db.example/restore_db",
        "VC_BRAIN_RESTORE_CONFIRM_EMPTY_TARGET": "restore_db",
        "VC_BRAIN_RUNTIME_DB_ROLE": "vc_runtime",
        "VC_BRAIN_TEST_SERVICE_HELPER": str(ROOT / "scripts/create_pg_service_file.py"),
        "TMPDIR": str(tmp_path),
    }

    result = subprocess.run(
        [str(ROOT / "scripts/restore_postgres.sh"), str(archive)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "must be empty" in result.stderr
    assert not calls.exists()
