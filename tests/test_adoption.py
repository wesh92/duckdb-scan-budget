import json

from jsonschema import Draft202012Validator

from ci.smoke_wheel import ROOT, run_adoption, wheel_consumer


def test_documented_adoption_from_installed_wheel():
    schema = json.loads(
        (ROOT / "docs/report-v1.schema.json").read_text(encoding="utf-8")
    )
    validator = Draft202012Validator(schema)
    with wheel_consumer() as (_, consumer, python, console, env):
        reports = run_adoption(consumer, python, console, env)

    assert [(report["command"], report["exit_code"]) for report in reports] == [
        ("measure", 0),
        ("check", 0),
        ("check", 1),
        ("check", 2),
    ]
    for report in reports:
        validator.validate(report)
