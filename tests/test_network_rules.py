"""Static guard-rails: data/app ingress rules must reference security groups, not CIDRs."""
import pathlib
import re

TF = pathlib.Path(__file__).resolve().parent.parent / "terraform" / "security.tf"


def blocks():
    text = TF.read_text(encoding="utf-8")
    pattern = r'resource "aws_vpc_security_group_ingress_rule" "(\w+)" \{(.*?)\n\}'
    return {m.group(1): m.group(2) for m in re.finditer(pattern, text, re.S)}


def test_ingress_rules_found():
    assert {"alb_http", "app_from_alb", "db_from_app"} <= set(blocks())


def test_db_and_app_ingress_never_use_cidr():
    for name, body in blocks().items():
        if name in {"app_from_alb", "db_from_app"}:
            assert "cidr_ipv4" not in body, f"{name} must reference a security group"
            assert "referenced_security_group_id" in body


def test_only_alb_is_open_to_internet():
    open_rules = [n for n, b in blocks().items() if '"0.0.0.0/0"' in b]
    assert open_rules == ["alb_http"]


def test_database_not_public():
    data = (TF.parent / "data.tf").read_text(encoding="utf-8")
    assert "publicly_accessible    = false" in data
    assert "storage_encrypted      = true" in data
