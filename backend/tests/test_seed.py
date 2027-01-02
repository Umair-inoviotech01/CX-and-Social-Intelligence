import seed


def test_seed_exits_when_user_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(seed, "find_user_id", lambda email: None)
    try:
        seed.seed("missing@example.com")
    except SystemExit as exc:
        assert "Sign up" in str(exc)
    else:
        raise AssertionError("seed should exit when the user does not exist")


def test_seed_makes_user_admin_of_test_org(monkeypatch) -> None:
    calls: list[tuple] = []
    monkeypatch.setattr(seed, "find_user_id", lambda email: "user-1")
    monkeypatch.setattr(seed, "get_or_create_test_org", lambda: 7)
    monkeypatch.setattr(
        seed,
        "upsert_admin_membership",
        lambda user_id, org_id: calls.append(("membership", user_id, org_id)),
    )
    monkeypatch.setattr(
        seed,
        "audit",
        lambda org_id, user_id, action, target: calls.append(
            ("audit", org_id, user_id, action, target)
        ),
    )
    monkeypatch.setattr(
        seed,
        "seed_sample_tags",
        lambda org_id: {
            "tags": [{"name": "Sample brand", "sample": True}],
            "created": 1,
        },
    )
    monkeypatch.setattr("app.tags.enqueue_org_tag_rules", lambda org_id: 1)

    seed.seed("user@example.com")

    assert calls[0] == ("membership", "user-1", 7)
    assert calls[1][0] == "audit"
    assert calls[1][1] == 7
    assert calls[1][3] == "seed.admin_membership"
