from api import __version__, contract


def test_the_committed_contract_is_what_the_api_serves():
    # Out of date: run `make contracts` and commit api/openapi.json (and web/src/api.gen.ts with it).
    assert contract.CONTRACT.read_text(encoding="utf-8") == contract.render()


def test_the_contract_carries_the_version_of_the_api():
    # A release bumps api/__init__.py: regenerate the contract in the same commit.
    assert contract.committed()["info"]["version"] == __version__


def test_every_route_of_the_contract_is_versioned_and_read_only():
    paths = contract.committed()["paths"]
    assert paths
    assert all(path.startswith("/v1/") for path in paths)
    assert {method for operations in paths.values() for method in operations} == {"get"}
