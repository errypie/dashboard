from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from dashboard.app import create_app


def make_client(tmp_path: Path) -> TestClient:
    app = create_app(mode="mock", data_dir=tmp_path / "state")
    return TestClient(app)


def test_system_info_and_default_services(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        info = client.get("/api/system/info")
        assert info.status_code == 200
        data = info.json()
        assert data["mode"] == "mock"
        assert data["services_total"] == 5
        assert data["services_active"] == 3
        assert data["services_failed"] == 1

        svcs = client.get("/api/services").json()
        ids = {s["id"] for s in svcs}
        assert {"meetbot", "gigaserve", "mail-tools", "truetrack", "report-writer"} == ids


def test_service_lifecycle_actions(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        # Restart failed report-writer -> becomes active
        r = client.post("/api/services/report-writer/action", json={"action": "restart"})
        assert r.status_code == 200
        assert r.json()["ok"] is True

        svc = client.get("/api/services/report-writer").json()
        assert svc["active_state"] == "active"
        assert svc["pid"] is not None

        # Stop meetbot -> inactive
        r2 = client.post("/api/services/meetbot/action", json={"action": "stop"})
        assert r2.status_code == 200
        svc2 = client.get("/api/services/meetbot").json()
        assert svc2["active_state"] == "inactive"
        assert svc2["pid"] is None

        # Disable & enable
        client.post("/api/services/meetbot/action", json={"action": "disable"})
        assert client.get("/api/services/meetbot").json()["enabled"] is False
        client.post("/api/services/meetbot/action", json={"action": "enable"})
        assert client.get("/api/services/meetbot").json()["enabled"] is True


def test_discover_and_registry_crud(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        discovered = client.get("/api/services/discover").json()
        unregistered = [u for u in discovered if not u["already_registered"]]
        assert any(u["unit"] == "giga-proxy.service" for u in unregistered)

        created = client.post(
            "/api/services",
            json={
                "name": "GIGA-PROXY",
                "unit": "giga-proxy.service",
                "description": "Custom proxy",
                "port": 8099,
            },
        )
        assert created.status_code == 201
        cid = created.json()["id"]

        patched = client.patch(f"/api/services/{cid}", json={"description": "Updated proxy"})
        assert patched.status_code == 200
        assert patched.json()["description"] == "Updated proxy"

        deleted = client.delete(f"/api/services/{cid}")
        assert deleted.status_code == 200
        assert client.get(f"/api/services/{cid}").status_code == 404


def test_config_validation_backup_and_restore(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        configs = client.get("/api/services/meetbot/configs").json()
        local_env = next(c for c in configs if c["label"] == "local.env")

        orig = client.get("/api/services/meetbot/configs/file", params={"path": local_env["path"]}).json()
        assert "MEETBOT_SYNC_INTERVAL" in orig["content"]

        # Invalid env syntax should be rejected when validate_syntax=True
        bad = client.put(
            "/api/services/meetbot/configs/file",
            json={"path": local_env["path"], "content": "NOT A VALID ENV LINE", "validate_syntax": True},
        ).json()
        assert bad["ok"] is False

        # Valid save creates a backup
        updated_body = orig["content"] + 'MEETBOT_CUSTOM="1"\n'
        good = client.put(
            "/api/services/meetbot/configs/file",
            json={"path": local_env["path"], "content": updated_body, "validate_syntax": True},
        ).json()
        assert good["ok"] is True
        assert good["backup_name"] is not None

        reloaded = client.get("/api/services/meetbot/configs/file", params={"path": local_env["path"]}).json()
        assert 'MEETBOT_CUSTOM="1"' in reloaded["content"]
        assert len(reloaded["backups"]) >= 1

        # Restore backup
        restored = client.post(
            "/api/services/meetbot/configs/restore",
            json={"path": local_env["path"], "backup_name": good["backup_name"]},
        ).json()
        assert restored["ok"] is True
        after_restore = client.get("/api/services/meetbot/configs/file", params={"path": local_env["path"]}).json()
        assert after_restore["content"] == orig["content"]

        # Path traversal outside service configs must be denied
        denied = client.get("/api/services/meetbot/configs/file", params={"path": "/etc/passwd"})
        assert denied.status_code == 403


def test_logs_and_git_update(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        logs = client.get("/api/services/meetbot/logs", params={"lines": 50}).json()
        assert len(logs) >= 1

        dl = client.get("/api/services/meetbot/logs/download")
        assert dl.status_code == 200
        assert "meetbot.service" in dl.text

        git_res = client.post(
            "/api/services/meetbot/git/update",
            json={"install_deps": True, "restart_after": True},
        ).json()
        assert git_res["ok"] is True
        assert git_res["git"]["behind"] == 0


def test_create_unit_wizard_and_import_all(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        # Import all unregistered units (giga-proxy.service)
        sync = client.post("/api/services/discover/import-all")
        assert sync.status_code == 200
        assert sync.json()["imported_count"] == 1
        assert "giga-proxy.service" in sync.json()["imported_units"]

        # Preview a brand-new unit
        payload = {
            "name": "CUSTOM-BOT",
            "unit": "custom-bot",
            "description": "Custom Python bot",
            "category": "bot",
            "working_dir": str(tmp_path / "custom-bot"),
            "exec_start": f'"{tmp_path / "custom-bot"}/.venv/bin/python" -m custom_bot --port 8811',
            "port": 8811,
            "env_file_content": 'BOT_TOKEN="demo"\nLOG_LEVEL="INFO"\n',
            "enable_after": True,
            "start_after": True,
        }
        prev = client.post("/api/units/preview", json=payload)
        assert prev.status_code == 200
        prev_data = prev.json()
        assert prev_data["unit"] == "custom-bot.service"
        assert "ExecStart=" in prev_data["unit_content"]
        assert prev_data["exists"] is False

        # Create & deploy the unit
        created = client.post("/api/units/create", json=payload)
        assert created.status_code == 201
        c_data = created.json()
        assert c_data["ok"] is True
        assert Path(c_data["unit_path"]).is_file()
        assert Path(c_data["env_file_path"]).is_file()
        assert c_data["service"]["active_state"] == "active"
        assert c_data["service"]["enabled"] is True

        # Duplicate create without overwrite returns 409
        dup = client.post("/api/units/create", json=payload)
        assert dup.status_code == 409

        # Overwrite=True succeeds
        payload["overwrite"] = True
        updated = client.post("/api/units/create", json=payload)
        assert updated.status_code == 201


def test_parse_unit_file_edge_cases(tmp_path: Path) -> None:
    from dashboard.config_manager import parse_unit_file

    unit_file = tmp_path / "edge.service"
    unit_file.write_text(
        "[Unit]\n"
        "Description=Edge Case Service\n\n"
        "[Service]\n"
        "WorkingDirectory=%h/apps/edge\n"
        "EnvironmentFile=-%h/apps/edge-config/local.env\n"
        "Environment=EDGE_PORT=8822\n"
        "ExecStart=-/usr/bin/python3 \\\n"
        "  -m edge_app --port=8833\n",
        encoding="utf-8",
    )
    parsed = parse_unit_file(str(unit_file))
    assert parsed["description"] == "Edge Case Service"
    assert str(Path.home()) in str(parsed["working_dir"])
    assert parsed["port"] == 8833
    assert len(parsed["env_files"]) == 1


def test_enable_file_logging_without_journalctl(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        src_before = client.get("/api/services/meetbot/logs/source").json()
        assert src_before["source_type"] == "mock"
        assert src_before["can_enable_file_logging"] is True

        enabled = client.post(
            "/api/services/meetbot/logs/enable-file",
            json={"restart_after": True},
        )
        assert enabled.status_code == 200
        e_data = enabled.json()
        assert e_data["ok"] is True
        assert e_data["backup_name"] is not None
        log_path = Path(e_data["log_file"])
        assert log_path.is_file()

        # Verify source switched to file
        src_after = client.get("/api/services/meetbot/logs/source").json()
        assert src_after["source_type"] == "file"
        assert src_after["log_file"] == str(log_path)

        # Append real log lines and verify tail reading + level parsing + filtering
        with log_path.open("a", encoding="utf-8") as f:
            f.write("2026-12-11T12:00:00Z INFO Service booted on 8780\n")
            f.write("2026-12-11T12:00:01Z ERROR Kerberos ticket expired\n")

        all_logs = client.get("/api/services/meetbot/logs", params={"lines": 50}).json()
        assert any("Service booted on 8780" in x["message"] for x in all_logs)
        err_logs = client.get("/api/services/meetbot/logs", params={"lines": 50, "level": "ERROR"}).json()
        assert len(err_logs) == 1
        assert err_logs[0]["level"] == "ERROR"
        assert "Kerberos ticket expired" in err_logs[0]["message"]


