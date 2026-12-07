from .conftest import API


def test_end_to_end_case_flow(db, anon):
    r = anon.post(
        f"{API}/auth/signup",
        {
            "email": "first@example.org",
            "password": "a-long-and-unusual-passphrase-9",
            "name": "First Admin",
        },
        format="json",
    )
    assert r.status_code == 201, r.content
    assert r.json()["role"] == "admin"
    r = anon.post(f"{API}/cases", {"title": "Chest pain triage", "description": "x"}, format="json")
    assert r.status_code == 201, r.content
    case = r.json()
    r = anon.get(f"{API}/cases", {"q": "chest"})
    assert [c["id"] for c in r.json()["results"]] == [case["id"]]
    r = anon.patch(
        f"{API}/cases/{case['id']}", {"title": "Chest pain", "expected_version": 1}, format="json"
    )
    assert r.status_code == 200, r.content
    r = anon.delete(f"{API}/cases/{case['id']}")
    assert r.status_code == 204
    r = anon.get(f"{API}/cases/{case['id']}/history")
    assert r.status_code == 200 and r.json()["results"][0]["action"] == "deleted"
