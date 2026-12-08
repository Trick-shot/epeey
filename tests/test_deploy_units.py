"""update.sh installs deploy/*.service on the server. A unit with PartOf=mysql.service stops whenever
MySQL stops, and PartOf never starts it again. Ubuntu's security updates stop MySQL and then start it,
so on 8 Dec 2026 that left Epeey down for hours. WantedBy=mysql.service starts it again with MySQL,
and only takes effect once systemctl enable or reenable has run."""

from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"


def directives(unit: Path) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for raw in unit.read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith(("#", ";", "[")) and "=" in line:
            key, value = line.split("=", 1)
            found.setdefault(key.strip(), []).extend(value.split())
    return found


def test_units_that_stop_with_mysql_also_start_with_it():
    units = sorted(DEPLOY.glob("*.service"))
    assert {u.name for u in units} >= {"gunicorn.service", "qcluster.service"}
    for unit in units:
        d = directives(unit)
        if "mysql.service" in d.get("PartOf", []):
            assert "mysql.service" in d.get("WantedBy", []), unit.name
            assert "mysql.service" in d.get("After", []), unit.name
        assert "multi-user.target" in d.get("WantedBy", []), unit.name


def test_deploy_applies_the_install_lines():
    assert "systemctl reenable" in (DEPLOY / "update.sh").read_text()
