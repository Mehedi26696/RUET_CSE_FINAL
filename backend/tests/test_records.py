import os
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.agent.retrieval import relevant_corrections
from app.agent.text import mask_for_bank
from app.api.records import linked_cases, run_names
from app.db.models import Case, Run, TransferGraph
from app.db.session import Session, engine


def theft(text, kind="STUDENT", frozen=()):
    return {
        "message": {"text": text, "customer": {"accounts": ["BC-1"]}},
        "accounts": {"BC-1": {"type": "SALARY"}, "NB-2": {"type": kind}},
        "money_trail": [{"ref": "TX-1"}],
        "frozen_money": list(frozen),
    }


def test_a_correction_reaches_a_similar_case_in_another_language():
    note = SimpleNamespace(id="c1", explanation="Tell the caller to file a police report", tags=[])
    before, now = theft("My money was stolen"), theft("amar taka chole gese")
    assert relevant_corrections([(note, before)], now) == [note]
    assert relevant_corrections([(note, before)], theft("dhaka branch", "BUSINESS", [{"ref": "TX"}])) == []
    question = {"message": {"text": "kokhon khulben"}}
    assert relevant_corrections([(note, before)], question) == []


def test_a_bank_sees_the_name_of_its_own_customer_even_if_they_bank_elsewhere_too():
    context = {
        "message": {"bank": "BCB"},
        "accounts": {
            "BC-1001": {"bank": "BCB", "owner": "Own Customer"},
            "DW-1002": {"bank": "DOEL", "owner": "Own Customer"},
            "NB-1003": {"bank": "NEON", "owner": "Other Person"},
        }
    }
    text = mask_for_bank("Own Customer BC-1001 DW-1002 paid Other Person NB-1003", context, "BCB")
    assert "Own Customer BC-1001" in text
    assert "Own Customer" not in mask_for_bank("Own Customer DW-1002", context, "DOEL")
    assert "DW-1002" not in text and "Other Person" not in text and "NB-1003" not in text


@pytest.mark.skipif(not os.getenv("TEST_DATABASE"), reason="Requires migrated PostgreSQL")
async def test_victims_of_the_same_criminal_account_are_linked_but_customers_of_one_shop_are_not():
    async with Session() as db:
        run = Run(source_env="pytest", city_run_id=str(uuid.uuid4()), starts_at=datetime.now(UTC), last_event_n=0)
        db.add(run)
        await db.flush()
        cases = []
        for victim, verdicts in [("BC-1", {"SK-9": "HONEST_SHOP"}), ("DW-2", {"SK-9": "HONEST_SHOP"}), ("OH-3", {})]:
            case = Case(
                run_uuid=run.id,
                message_id=victim,
                bank="BCB",
                context={"message": {"customer": {"accounts": [victim]}}, "verdicts": verdicts},
            )
            db.add(case)
            await db.flush()
            cases.append(case)
        for case, target in [(0, "NB-7"), (1, "NB-7"), (0, "SK-9"), (1, "SK-9"), (1, "CASH"), (2, "CASH")]:
            db.add(
                TransferGraph(
                    case_uuid=cases[case].id, ref=f"TX-{case}-{target}", from_account=cases[case].message_id,
                    from_bank="BCB", to_account=target, to_bank="NEON", amount=100,
                )
            )  # fmt: skip
        await db.flush()
        first, third = await linked_cases(db, cases[0]), await linked_cases(db, cases[2])
        await db.rollback()
    await engine.dispose()
    assert [(link["id"], link["accounts"]) for link in first] == [(cases[1].id, ["NB-7"])]
    assert third == []


@pytest.mark.skipif(not os.getenv("TEST_DATABASE"), reason="Requires migrated PostgreSQL")
async def test_two_cities_with_the_same_run_number_do_not_mix():
    name, start = str(uuid.uuid4()), datetime.now(UTC)
    async with Session() as db:
        runs = [
            Run(
                source_env=f"pytest:{i}",
                city_run_id=name,
                starts_at=start,
                created_at=start + timedelta(minutes=i),
                last_event_n=0,
            )
            for i in range(3)
        ]
        db.add_all(runs)
        await db.flush()
        # The first one never got a message, so it doesn't use up the name.
        db.add_all([Case(run_uuid=r.id, message_id="MSG-1", bank="BCB", context={}) for r in runs[1:]])
        await db.flush()
        names = await run_names(db)
        assert [names[r.id] for r in runs] == [name, name, f"{name} (2)"]
        await db.rollback()
    await engine.dispose()
