"""Frozen bilingual (EN/PL) benchmark and edge-case tests for ai-text-detect and subagents.

Run: python3 -I scripts/test_ai_text.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.ai_text import analyze_text, detect_language  # noqa: E402
from agentic.yaml_frontmatter import split_frontmatter  # noqa: E402

CLI = REPO / "scripts" / "ai_text_detect.py"

AI_SAMPLES: list[dict] = [
    {
        "id": "ai_en_blog",
        "lang": "en",
        "text": (
            "In today's fast-paced digital landscape, observability plays a pivotal role in building "
            "robust and scalable distributed systems. Moreover, organizations must leverage "
            "comprehensive telemetry—metrics, logs, and traces—to seamlessly navigate the complexity "
            "of modern microservices architectures. It is worth noting that adopting OpenTelemetry 1.24 "
            "is not just a technical upgrade, but a transformative shift that empowers teams to foster "
            "reliability, velocity, and clarity. Furthermore, cutting-edge tracing dashboards streamline "
            "incident response by 40% while reducing alert fatigue across 12 backend services. "
            "Ultimately, investing in unified observability stands as a testament to engineering maturity "
            "and unlocks lasting operational resilience."
        ),
        "humanized": (
            "When a distributed system breaks at 2 a.m., you want to find the bad request fast. "
            "Good telemetry helps you do that. We rolled out OpenTelemetry 1.24 across 12 backend "
            "services to collect metrics, logs, and traces in one place instead of bouncing between "
            "four separate tools. The biggest difference showed up during outages. On-call engineers "
            "cut incident response times by 40% because the trace waterfall pointed straight to the "
            "slow database call, and noisy paging alerts dropped sharply once we stopped firing "
            "duplicates from every downstream retry. Honestly, the migration took two boring sprints "
            "of wiring context headers, yet nobody wants to go back to grepping raw pod logs."
        ),
        "required_facts": ["OpenTelemetry 1.24", "12", "40%"],
    },
    {
        "id": "ai_en_cv",
        "lang": "en",
        "text": (
            "Throughout my career at Northwind Labs from 2022 to 2025, I spearheaded transformative "
            "initiatives to streamline CI/CD pipelines across 18 repositories. Moreover, I leveraged "
            "innovative caching strategies to foster developer productivity, reliability, and speed. "
            "It is important to note that this was not merely an infrastructure update, but a holistic "
            "overhaul that reduced median build times from 14 minutes to 6 minutes—saving 90 engineer "
            "hours monthly—while cutting cloud runner costs by 28%. Additionally, I mentored 4 junior "
            "engineers to elevate code review standards across the platform team. In conclusion, my "
            "comprehensive background stands as a testament to delivering measurable impact in "
            "ever-evolving environments."
        ),
        "humanized": (
            "At Northwind Labs (2022-2025), I maintained and sped up CI/CD pipelines across 18 "
            "repositories. Most of the slowness came from cold dependency installs and uncached "
            "Docker layers, so I moved shared builds onto remote layer caching and split flaky "
            "integration tests into a separate nightly stage. Median build time dropped from 14 "
            "minutes to 6 minutes. That saved roughly 90 engineer hours a month and cut cloud runner "
            "spend by 28%. I also paired with 4 junior engineers on pull requests and flaky-test "
            "debugging so the platform team wouldn't bottleneck every release on me when I took a week off."
        ),
        "required_facts": ["Northwind Labs", "2022", "2025", "18", "14", "6", "90", "28%", "4"],
    },
    {
        "id": "ai_en_product",
        "lang": "en",
        "text": (
            "We are thrilled to unveil Relay 3.2—a groundbreaking release designed to empower teams "
            "with seamless workflow automation. Furthermore, this vibrant new dashboard showcases a "
            "nuanced blend of speed, simplicity, and power to elevate everyday collaboration. "
            "When it comes to managing customer tickets, teams no longer need to delve into fragmented "
            "spreadsheets; instead, Relay 3.2 handles 2,500 events per second with 99.95% uptime. "
            "Additionally, automated routing rules streamline triage across billing, security, and "
            "onboarding queues. It is worth noting that migration from Relay 2.x takes under 20 minutes "
            "for workspaces with 500 users. Overall, Relay 3.2 is a game-changer that unlocks "
            "unprecedented efficiency for growing teams."
        ),
        "humanized": (
            "Relay 3.2 is out today. The release fixes the two things support leads complained about "
            "most: slow queue filtering and brittle manual routing. You can now route tickets "
            "automatically across billing, security, and onboarding without maintaining fragile webhook "
            "scripts or exporting rows into spreadsheets. Under load testing, the new worker handled "
            "2,500 events per second while holding 99.95% uptime. Upgrading from Relay 2.x takes "
            "under 20 minutes for a workspace with 500 users, and we kept the old rule format running "
            "read-only for two weeks so you can compare matches before switching over completely."
        ),
        "required_facts": ["Relay 3.2", "2,500", "99.95%", "Relay 2.x", "20", "500"],
    },
    {
        "id": "ai_pl_tech",
        "lang": "pl",
        "text": (
            "W dzisiejszym dynamicznie zmieniającym się środowisku technologicznym monitoring "
            "systemów rozproszonych odgrywa kluczową rolę w zapewnieniu stabilności aplikacji. "
            "Warto zauważyć, że wdrożenie platformy Prometheus 2.51 nie jest tylko zmianą "
            "narzędzia, ale także kompleksowym krokiem w stronę większej niezawodności, wydajności "
            "i przejrzystości. Co więcej, innowacyjne reguły alertowania pozwalają zoptymalizować "
            "reakcję na incydenty—skracając średni czas naprawy z 45 minut do 18 minut w 9 "
            "mikroserwisach. Ponadto centralizacja metryk otwiera nowe możliwości analizy trendów "
            "obciążenia CPU oraz pamięci. Podsumowując, nowoczesne podejście do obserwowalności "
            "stanowi świadectwo dojrzałości zespołu i gwarantuje bezproblemowe skalowanie usług "
            "w przyszłości oraz długoterminową przewagę technologiczną."
        ),
        "humanized": (
            "Gdy aplikacja rozproszona pada w środku nocy, liczy się szybkie znalezienie przyczyny. "
            "Po wdrożeniu Prometheus 2.51 w 9 mikroserwisach przestaliśmy zgadywać, który kontener "
            "zapycha pamięć albo CPU. Przepisałem też reguły alertowania, bo stare wysyłały po kilka "
            "powiadomień przy każdym chwilowym skoku ruchu. W efekcie średni czas naprawy awarii "
            "spadł z 45 minut do 18 minut. Zespół zbiera teraz wszystkie metryki w jednym miejscu i "
            "łatwiej planuje limity zasobów przed większymi wdrożeniami. W sumie konfiguracja zajęła "
            "nam niecały tydzień, a dyżury zrobiły się wyraźnie spokojniejsze. Kolejny krok to dodanie "
            "prostych dashboardów dla nowych osób w zespole."
        ),
        "required_facts": ["Prometheus 2.51", "9", "45", "18", "CPU"],
    },
    {
        "id": "ai_pl_business",
        "lang": "pl",
        "text": (
            "Należy podkreślić, że migracja hurtowni danych firmy Kora Analytics w okresie od marca "
            "do czerwca 2026 była niezwykle istotnym projektem transformacyjnym. W dobie rosnących "
            "wymagań biznesowych zespół musiał nie tylko przyspieszyć raportowanie, lecz także "
            "zapewnić najwyższą jakość danych dla 140 analityków. Ponadto wdrożyliśmy wielowymiarowe "
            "testy spójności, przejrzystości i bezpieczeństwa—redukując błędy nocnych zadań ETL o 62%. "
            "Co więcej, nowe indeksy partycjonowane pozwoliły zoptymalizować koszty zapytań w chmurze "
            "o 35% w skali kwartału. Reasumując, przełomowy projekt firmy Kora Analytics stanowi "
            "świadectwo skutecznej synergii pomiędzy zespołem danych a działami operacyjnymi "
            "oraz wyznacza nowy standard jakości raportowania."
        ),
        "humanized": (
            "Od marca do czerwca 2026 przenieśliśmy hurtownię danych w Kora Analytics na nową bazę. "
            "Chodziło o dwie proste rzeczy: żeby raporty dla 140 analityków ładowały się szybciej i "
            "żeby nocne ETL przestały się wysypywać bez ostrzeżenia. Dodaliśmy automatyczne testy "
            "spójności i sprawdzanie uprawnień przed publikacją tabel. Liczba błędów w zadaniach "
            "nocnych spadła o 62%. Po przejściu na tabele partycjonowane rachunki za zapytania "
            "chmurowe zmniejszyły się o 35% w pierwszym kwartale. Najwięcej czasu zeszło na porządkowaniu "
            "starych schematów z działami operacyjnymi, bo część kolumn miała już po trzy różne definicje. "
            "Teraz przy każdym nowym raporcie od razu spisujemy krótką definicję metryk w repo."
        ),
        "required_facts": ["Kora Analytics", "2026", "140", "ETL", "62%", "35%"],
    },
]

HUMAN_SAMPLES: list[dict] = [
    {
        "id": "hu_en_postmortem",
        "lang": "en",
        "text": (
            "Yesterday's checkout outage lasted 19 minutes, starting at 14:07 UTC right after we "
            "bumped the payment worker from 2.8.1 to 2.8.2. Turns out the new connection pool "
            "defaulted to 5 sockets instead of 25, so requests queued up until Nginx timed out. "
            "I rolled back the tag at 14:26 UTC and traffic recovered in less than a minute. "
            "Weirdly, staging never caught it because our load script only opens 3 concurrent buyers. "
            "Next week I'll add a check against pool size in CI and raise staging concurrency to 40 "
            "so we actually hit the ceiling before prod does. I'll also note the rollback command right "
            "at the top of the worker README."
        ),
    },
    {
        "id": "hu_en_cv",
        "lang": "en",
        "text": (
            "I spent three years on the billing backend at Helion Software, mostly writing Python "
            "and PostgreSQL queries for invoice generation and SEPA retries. Our biggest mess was a "
            "monthly batch job that ran for 6 hours and sometimes billed EU accounts twice after a "
            "network blip. I added idempotency keys, split the job by tenant shard, and got runtime "
            "down to 38 minutes with zero duplicate charges over the next 14 months. I also kept an "
            "on-call runbook updated so new hires didn't have to ping me for every failed bank file."
        ),
    },
    {
        "id": "hu_en_opinion",
        "lang": "en",
        "text": (
            "Honestly, I stopped reading release announcements that spend four paragraphs explaining "
            "why software matters. Just tell me what broke, what got faster, and whether I need to "
            "change a config flag. Last Tuesday I upgraded a CLI tool on macOS and spent half an "
            "hour wondering why my alias stopped working. The changelog had buried a renamed flag "
            "under a giant section about developer experience. That's the kind of thing that makes "
            "people pin old versions forever. Give me a plain bullet list of breaking changes and "
            "I'll actually upgrade on day one."
        ),
    },
    {
        "id": "hu_pl_diary",
        "lang": "pl",
        "text": (
            "Wczoraj siedziałem pół wieczoru nad tym dziwnym błędem w eksporcie PDF na macOS. "
            "Na Windowsie wszystko przechodziło za pierwszym razem, a u mnie polskie ogonki znikały "
            "w nagłówku tabeli. Okazało się, że domyślny font fallback nie miał znaków z Latin Extended "
            "i cicho podmieniał je na spacje. Wrzuciłem jawnie czcionkę Inter z lokalnego katalogu "
            "i sprawdziłem wydruk na trzech różnych CV. Teraz `ą`, `ę`, `ł` i `ź` wyświetlają się "
            "normalnie. Jeszcze muszę tylko podbić wersję paczki i dopisać krótki test regresji, żeby "
            "ktoś przypadkiem nie cofnął tej ścieżki przy następnym sprzątaniu. Jak tylko przejdzie CI, "
            "wrzucę nową wersję na repo i dam znać Ani."
        ),
    },
    {
        "id": "hu_pl_update",
        "lang": "pl",
        "text": (
            "Hej, krótkie podsumowanie z tego tygodnia przed naszym spotkaniem w piątek. "
            "Poprawiłem parser plików CSV z banku, bo od środy potrafiły wpadać kwoty z przecinkiem "
            "i dodatkową spacją na końcu linii. Dodałem też 4 testy na dziwne przypadki, więc "
            "import nie powinien już się wywalać. Niestety migracji tabeli transakcji jeszcze nie "
            "puściłem na staging — czekam, aż Tomek potwierdzi backup z 2026-12-18. Jeśli dostanę "
            "zielone światło rano, zamknę to przed południem i wrzucę link do podglądu na czat. "
            "Daj znać, czy chcesz, żebym na piątkowe spotkanie dorzucił też krótki zrzut z logów "
            "importu za ostatni miesiąc, bo było tam jeszcze jedno małe ostrzeżenie o kodowaniu znaków."
        ),
    },
]


def main() -> int:
    fails: list[str] = []

    # 1. Corpus accuracy (>= 85%)
    correct = 0
    total = len(AI_SAMPLES) + len(HUMAN_SAMPLES)
    print("=== Corpus Evaluation (10 samples: 5 AI, 5 Human) ===")
    for item in AI_SAMPLES:
        res = analyze_text(item["text"])
        wc = res["word_count"]
        if wc < 90:
            fails.append(f"{item['id']}: word_count {wc} < 90")
        if res["language"] != item["lang"]:
            fails.append(f"{item['id']}: lang expected {item['lang']}, got {res['language']}")
        ok = res["score"] >= 55
        correct += int(ok)
        print(f"  AI    {item['id']:<18} lang={res['language']} words={wc:<3} score={res['score']:<3} ({res['verdict']}) {'OK' if ok else 'MISS'}")
    for item in HUMAN_SAMPLES:
        res = analyze_text(item["text"])
        wc = res["word_count"]
        if wc < 90:
            fails.append(f"{item['id']}: word_count {wc} < 90")
        if res["language"] != item["lang"]:
            fails.append(f"{item['id']}: lang expected {item['lang']}, got {res['language']}")
        ok = res["score"] < 35
        correct += int(ok)
        print(f"  HUMAN {item['id']:<18} lang={res['language']} words={wc:<3} score={res['score']:<3} ({res['verdict']}) {'OK' if ok else 'MISS'}")

    acc = correct / total
    print(f"Accuracy: {correct}/{total} ({acc:.0%})")
    if acc < 0.85:
        fails.append(f"accuracy {acc:.0%} < 85%")

    # 2. Humanizer paired checks (score <= 25, facts intact, word count ±25%)
    print("\n=== Humanized Rewrites Check (5 AI samples) ===")
    for item in AI_SAMPLES:
        orig = analyze_text(item["text"])
        hum = analyze_text(item["humanized"])
        ratio = hum["word_count"] / max(1, orig["word_count"])
        missing = [f for f in item["required_facts"] if f.lower() not in item["humanized"].lower()]
        ok = hum["score"] <= 25 and not missing and (0.75 <= ratio <= 1.25)
        print(
            f"  {item['id']:<18} {orig['score']:>3} -> {hum['score']:<3} "
            f"len_ratio={ratio:.2f} missing={missing} {'OK' if ok else 'FAIL'}"
        )
        if hum["score"] > 25:
            fails.append(f"{item['id']}: humanized score {hum['score']} > 25 (signals={hum['signals']})")
        if missing:
            fails.append(f"{item['id']}: missing required facts {missing}")
        if not (0.75 <= ratio <= 1.25):
            fails.append(f"{item['id']}: word ratio {ratio:.2f} outside [0.75, 1.25]")

    # 3. Edge cases & CLI behavior
    print("\n=== Edge Cases & CLI ===")
    empty_res = analyze_text("")
    assert empty_res["word_count"] == 0 and empty_res["confidence"] == "low" and empty_res["score"] == 0, empty_res
    short_res = analyze_text("This is a short note about latency and retries.")
    assert short_res["confidence"] == "low" and any("Short sample" in c for c in short_res["caveats"]), short_res
    code_only = analyze_text("```python\n# delve tapestry pivotal\nprint('x')\n```")
    assert code_only["word_count"] == 0 and code_only["score"] == 0, code_only
    # Regressions from Maker-Checker audit
    cert_res = analyze_text("Certainly! Here is a clean sentence about nothing.")
    assert any(s["id"] == "lexical_ai_tells" and "chatbot wrapper" in s["matches"] for s in cert_res["signals"]), cert_res
    rola_res = analyze_text("System odgrywa kluczową rolę w firmie.")
    assert rola_res["metrics"]["lexical_tell_count"] == 1, rola_res
    nie_tylko_res = analyze_text("Ten moduł nie tylko zapisuje logi do pliku, ale także wysyła metryki na serwer.")
    assert [s["id"] for s in nie_tylko_res["signals"]] == ["not_x_but_y"], nie_tylko_res
    cross_sent = analyze_text("Skrypt zapewnia kopię zapasową. Skutecznie działa co noc.")
    assert cross_sent["metrics"]["lexical_tell_count"] == 0, cross_sent
    assert detect_language("Sprawdziłem wczoraj błąd w tabeli i działa.") == "pl"
    assert detect_language("I checked the table error yesterday and it works.") == "en"

    # CLI stdin --json
    r_stdin = subprocess.run(
        [sys.executable, "-I", str(CLI), "--json"],
        input=AI_SAMPLES[0]["text"], capture_output=True, text=True, check=False,
    )
    assert r_stdin.returncode == 0, r_stdin.stderr
    parsed = json.loads(r_stdin.stdout)
    for k in ("score", "verdict", "confidence", "language", "word_count", "sentence_count", "metrics", "signals", "caveats"):
        assert k in parsed, f"missing key {k}"

    # CLI file + text output
    with tempfile.TemporaryDirectory() as d:
        fp = Path(d) / "sample.txt"
        fp.write_text(HUMAN_SAMPLES[3]["text"], encoding="utf-8")
        r_file = subprocess.run(
            [sys.executable, "-I", str(CLI), str(fp)],
            capture_output=True, text=True, check=False,
        )
        assert r_file.returncode == 0 and "lang=pl" in r_file.stdout, r_file.stdout

        # Missing file -> exit 2, no traceback
        r_miss = subprocess.run(
            [sys.executable, "-I", str(CLI), str(Path(d) / "nope.txt")],
            capture_output=True, text=True, check=False,
        )
        assert r_miss.returncode == 2 and "Traceback" not in r_miss.stderr, (r_miss.returncode, r_miss.stderr)

    # 4. Subagent frontmatter contracts
    for agent_name in ("ai-detector.md", "text-humanizer.md"):
        ap = REPO / ".rulesync" / "subagents" / agent_name
        assert ap.is_file(), f"missing {ap}"
        fm, body = split_frontmatter(ap.read_text(encoding="utf-8"))
        assert fm.get("name") == ap.stem, fm
        desc = str(fm.get("description") or "")
        assert 20 <= len(desc) <= 150, f"{agent_name} description len={len(desc)}: {desc!r}"
        assert "call" in desc.lower(), f"{agent_name} description missing when-to-call hint: {desc!r}"
        assert "ai-text-detect" in body, f"{agent_name} body missing ai-text-detect reference"

    det_fm, _ = split_frontmatter((REPO / ".rulesync" / "subagents" / "ai-detector.md").read_text(encoding="utf-8"))
    assert "disallowedTools" in (det_fm.get("claudecode") or {}), "ai-detector must set disallowedTools for Claude"
    det_agy_tools = (det_fm.get("antigravity-ide") or {}).get("tools") or []
    assert "write_file" not in det_agy_tools and "edit_file" not in det_agy_tools, det_agy_tools

    print("  Edge cases, CLI, and subagent frontmatter OK")
    if fails:
        print("\nFAILURES:")
        for f in fails:
            print(f"  - {f}")
        return 1
    print("\nALL ai_text checks passed!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
