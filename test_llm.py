"""
Quick LLM smoke test — run directly with:
    TalkMoniAI\Scripts\python.exe test_llm.py

Tests three things:
  1. Raw complete() call — verifies API key + model name work
  2. LexiFinance prompt — verifies the financial term explanation flow
  3. ProspectBot extraction prompt — verifies JSON extraction works
"""

import asyncio
import time
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))


async def test_raw_call():
    print("\n── Test 1: Raw LLM call ──────────────────────────────")
    from app.services.llm_service import complete, LLMServiceError
    try:
        t0 = time.time()
        result = await complete(
            prompt="Say exactly: HELLO_FINAMBOA",
            system="You are a test assistant. Follow instructions exactly.",
            max_tokens=20,
        )
        elapsed = round(time.time() - t0, 2)
        print(f"✓ Response ({elapsed}s): {result.strip()}")
        assert "HELLO_FINAMBOA" in result, f"Unexpected response: {result}"
        print("✓ Content check passed")
    except LLMServiceError as e:
        print(f"✗ LLMServiceError: {e}")
    except Exception as e:
        print(f"✗ Unexpected error: {type(e).__name__}: {e}")


async def test_lexifinance():
    print("\n── Test 2: LexiFinance — explain 'taux débiteur' in FR ──")
    from app.agents.fin_advisor import explain_term
    try:
        t0 = time.time()
        result = await explain_term(term="taux débiteur", language="FR", db=None)
        elapsed = round(time.time() - t0, 2)
        print(f"✓ Fallback used: {result['fallback']}")
        print(f"✓ Response ({elapsed}s):")
        print(f"  {result['explanation'][:200]}")
    except Exception as e:
        print(f"✗ Error: {type(e).__name__}: {e}")


async def test_lexifinance_pidgin():
    print("\n── Test 3: LexiFinance — explain 'crédit' in Pidgin ────")
    from app.agents.fin_advisor import explain_term
    try:
        t0 = time.time()
        result = await explain_term(term="crédit", language="Pidgin", db=None)
        elapsed = round(time.time() - t0, 2)
        print(f"✓ Fallback used: {result['fallback']}")
        print(f"✓ Response ({elapsed}s):")
        print(f"  {result['explanation'][:200]}")
    except Exception as e:
        print(f"✗ Error: {type(e).__name__}: {e}")


async def test_prospect_extraction():
    print("\n── Test 4: ProspectBot — field extraction from conversation ──")
    from app.services.llm_service import complete, LLMServiceError

    history = """assistant: Bonjour ! Puis-je avoir votre nom complet ?
user: Je m'appelle Marie Ngono
assistant: Merci Marie. Quelle est votre activité principale ?
user: Je suis commerçante, je vends des pagnes au marché
assistant: Quelle est votre tranche de revenus mensuels ?
user: Entre 100 000 et 200 000 XAF
assistant: Quel produit financier vous intéresse ?
user: Je voudrais un crédit"""

    prompt = f"""Given the following conversation history, extract the four qualification fields.
Return a JSON object with keys: name, activity_type, income_range, product_interest, all_collected.

Conversation:
{history}

Return ONLY valid JSON."""

    try:
        t0 = time.time()
        raw = await complete(prompt=prompt, system="You are a data extraction assistant. Return only valid JSON.", max_tokens=256)
        elapsed = round(time.time() - t0, 2)
        import json
        data = json.loads(raw.strip())
        print(f"✓ Extracted ({elapsed}s):")
        for k, v in data.items():
            print(f"  {k}: {v}")
        assert data.get("all_collected") is True, "all_collected should be True"
        print("✓ all_collected = True ✓")
    except LLMServiceError as e:
        print(f"✗ LLMServiceError: {e}")
    except Exception as e:
        print(f"✗ Error: {type(e).__name__}: {e}")
        import traceback; traceback.print_exc()


async def main():
    print("=" * 55)
    print("  FinaMboa LLM Smoke Test")
    print("=" * 55)

    await test_raw_call()
    await test_lexifinance()
    await test_lexifinance_pidgin()
    await test_prospect_extraction()

    print("\n" + "=" * 55)
    print("  Done")
    print("=" * 55)


if __name__ == "__main__":
    asyncio.run(main())
