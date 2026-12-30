# Mocking Gates & Testing Anti-Patterns

Consult whenever adding a mock, spy, fixture helper, or assertion.

## 1. Mirror / Tautological Assertions

Recomputing the expected value with the code under test passes by construction — it can never catch a bug in that logic.

```python
# ❌ Bad: both sides run the same helper
items = [{"price": 10}, {"price": 5}]
expected = sum(i["price"] for i in items)
assert calculate_total(items) == expected

# ✅ Good: hand-derived literal from the spec
assert calculate_total([{"price": 10}, {"price": 5}]) == 15
```

## 2. Change Detectors & Source-Text Greps

Testing a constant's literal value or grepping a file proves only that the source equals itself: it breaks on harmless refactors and sleeps through real bugs.

```python
# ❌ Bad: change detector
assert MAX_RETRIES == 3
assert "retry" in Path("client.py").read_text()

# ✅ Good: test observable behavior that depends on the decision
attempts = 0
def flaky():
    nonlocal attempts
    attempts += 1
    raise TimeoutError("boom")

with pytest.raises(TimeoutError):
    retry_call(flaky)
assert attempts == 3
```

## 3. Implementation-Coupled Tests (Bypassing the Seam)

```python
# ❌ Bad: checks internal SQL row or private method instead of public contract
create_user({"name": "Ada"})
assert db.execute("SELECT name FROM users").fetchone()[0] == "Ada"

# ✅ Good: verifies through the public interface
user = create_user({"name": "Ada"})
assert get_user(user.id).name == "Ada"
```

## 4. Asserting on Mocks & Mocking Too High

Mock at the **system boundary** (network transport, paid CLI, clock), never internal modules. Learn every side effect of the method you replace so your mock does not swallow state changes downstream logic depends on.

```typescript
// ❌ Bad: asserts mock existence, or swallows config write side effect
expect(screen.getByTestId("sidebar-mock")).toBeInTheDocument();
vi.mock("./toolCatalog", () => ({ discover: vi.fn().mockResolvedValue(undefined) }));

// ✅ Good: real component + real side effects; mock only the transport below
expect(screen.getByRole("navigation")).toBeInTheDocument();
vi.mock("./httpClient"); // returns complete real API response shape
```

## 5. Mock Drift (Partial Fixtures)

Mocking only the 2 fields a test currently reads hides breakage when production code starts reading a 3rd field or receives an unexpected status/null from the real API.

- Build mock responses from real recorded payloads, typed schemas, or OpenAPI docs — include all documented fields (and `null` where the real API can return `null`).
- Give each branch (success, 4xx, 5xx, malformed JSON, timeout) its own explicit fixture so the wrong branch cannot accidentally satisfy a loose catch-all fake.

## 6. Horizontal Slicing vs Vertical Slices

- **❌ Horizontal**: write 20 test functions up front against imagined APIs, then write all production code. Tests lock into shape rather than behavior and pass blindly.
- **✅ Vertical**: one seam -> one failing test -> minimal code to pass -> repeat. Each slice informs the next.

## 7. Test-Only Methods on Production Classes

If a method (`resetForTests()`, `destroy()`) is called only from test files and production does not own that lifecycle, move it into a test helper/fixture.

## 8. Arbitrary `sleep`

Fixed `time.sleep(2)` makes suites both slow and flaky under CI load. Poll a readiness predicate with a short interval (`0.05s`) and a bounded deadline (`5s–10s`), or inject a controllable fake clock.

## 9. False-Green Exit-0 & Silent Skips

A suite that runs zero tests, globs zero files, or silently skips when a dependency is missing exits `0` while proving nothing.

```python
# ❌ Bad: passes if directory moved, glob matched 0 files, or partial skip fired
@pytest.mark.skipif(not shutil.which("pwsh"), reason="no pwsh")
def test_installer_and_node_script():
    for f in Path("scripts").glob("*.sh"):
        assert subprocess.run(["bash", "-n", str(f)]).returncode == 0

# ✅ Good: assert non-zero work, cover ALL deps in skip guard, and prove failure on bad input
@pytest.mark.skipif(not (shutil.which("pwsh") and shutil.which("node")), reason="missing pwsh or node")
def test_installer_and_node_script(tmp_path):
    files = sorted(Path("scripts").glob("*.sh"))
    assert len(files) >= 1, "no shell scripts matched"
    for f in files:
        assert subprocess.run(["bash", "-n", str(f)]).returncode == 0
    bad = tmp_path / "bad.sh"
    bad.write_text("if then\n", encoding="utf-8")
    assert subprocess.run(["bash", "-n", str(bad)]).returncode != 0
```

## 12-Item Smell Audit (Run Before Finishing)

- [ ] Setup and assertion share the same computed object/expression?
- [ ] Test can fail only on crash/exception/missing selector (no real behavioral assertion)?
- [ ] Test fails on intentional refactors/wording changes instead of accidental bugs?
- [ ] Expected values hidden inside loops/builders/helpers instead of readable literals?
- [ ] Test greps source text instead of executing the artifact?
- [ ] Mock setup is longer than the test body (switch to a real temp integration test)?
- [ ] Asserting on a `*-mock` test ID or only `assert_called()` with no outcome check?
- [ ] Mock omits documented fields or returns an impossible shape?
- [ ] Production code contains a method or branch used only by tests?
- [ ] Missing negative/error/boundary case — check the Mutation-Kill Audit in `SKILL.md`?
- [ ] Check could exit `0` with 0 collected tests, 0 matched files, or no produced artifact?
- [ ] Skip guard misses a dependency, or unexpected skips/untested platforms went unreported?
