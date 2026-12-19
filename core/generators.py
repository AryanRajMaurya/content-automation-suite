"""LLM text generation: scripts, hashtags, subtext, video search queries.

Consolidates InstaPoster fetch_literary_content/generate_hashtags/
generate_subtext and PostMaker script_generator/video_search_query_generator
onto a single OpenAI-compatible chat backend, with offline fallbacks so the
pipeline still runs (with template text) when no API key is configured.
"""
import json
import os
import re


def _chat(system, user, cfg, temperature=0.9):
    """One chat completion; raises EnvironmentError without OPENAI_API_KEY."""
    from openai import OpenAI

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise EnvironmentError("OPENAI_API_KEY is not set.")
    client = OpenAI(api_key=api_key)
    response = client.chat.completions.create(
        model=cfg.get("openai", {}).get("model", "gpt-4o"),
        temperature=temperature,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )
    return (response.choices[0].message.content or "").strip()


def _extract_json(content):
    """Parse a JSON object out of an LLM reply (handles code fences)."""
    content = content.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        start, end = content.find("{"), content.rfind("}")
        if start != -1 and end > start:
            return json.loads(content[start : end + 1])
        raise


SCRIPT_SYSTEM = (
    "You are a creative short-form content writer for Instagram reels and "
    "YouTube Shorts. Write engaging, grammatically flawless voice-over text "
    "under 140 words (max 60 seconds when spoken). Start with a scroll-stopping "
    "hook in the first 3 seconds and end with a punchy closing line. No visual "
    "descriptions, no hashtags, no asterisks, no stage directions - output only "
    "the spoken text. Strictly return a parsable JSON object: {\"script\": \"...\"}."
)


def generate_script(topic, cfg):
    """Generate a short voice-over script for a topic."""
    try:
        content = _chat(SCRIPT_SYSTEM, f"Topic: {topic}", cfg)
        return _extract_json(content)["script"].strip()
    except EnvironmentError:
        return (
            f"Here is something most people never realize about {topic}. "
            "It shapes the way you think, the choices you make, and the "
            "results you get - quietly, every single day. Once you see it, "
            "you cannot unsee it. Pay attention, because this changes "
            "everything. Follow for more."
        )


HASHTAG_SYSTEM = (
    "Generate 25-30 engaging, relevant, comma-separated hashtags for the given "
    "topic and content. Mix niche-specific, industry, and popular tags "
    "(e.g. #fyp, #trending, #viral, #instagram, #instagood). Format: "
    "'#tag1, #tag2, ...'. Output only the hashtags."
)


def generate_hashtags(topic, content, cfg):
    """Return a comma-separated hashtag string for topic + content."""
    try:
        return _chat(
            HASHTAG_SYSTEM, f"Topic: {topic}\nContent: {content}", cfg, temperature=0.7
        )
    except EnvironmentError:
        slug = re.sub(r"[^a-z0-9]", "", topic.lower())
        base = [f"#{slug}" if slug else "#content"]
        generic = [
            "#fyp", "#trending", "#viral", "#instagram", "#instagood",
            "#reels", "#explore", "#explorepage", "#motivation", "#mindset",
        ]
        return ", ".join((base + generic)[:30])


SUBTEXT_SYSTEM = (
    "You are a concise summarizer. Given a topic and content, output one short "
    "caption heading (max 12 words). No hashtags, no quotes, no extra text."
)


def generate_subtext(topic, content, cfg):
    """Short caption/heading for a post."""
    try:
        return _chat(
            SUBTEXT_SYSTEM, f"Topic: {topic}\nContent: {content}", cfg, temperature=0.7
        )
    except EnvironmentError:
        return f"{topic.capitalize()} - watch till the end."


SEARCH_QUERY_SYSTEM = (
    "Given a video script and timed captions, extract up to three visually "
    "concrete English search keywords per time segment for finding background "
    "stock videos. Keywords must depict something visual ('rainy street', "
    "'cat sleeping'), never abstract ideas ('emotional moment'). Segments must "
    "be consecutive, cover the whole video, and each span 2-4 seconds. Return "
    "only JSON: [[[t1, t2], [\"kw1\", \"kw2\", \"kw3\"]], ...]."
)


def generate_video_search_queries(script, timed_captions, cfg):
    """Timed Pexels search queries: [[(t1, t2), [keywords...]], ...]."""
    if not timed_captions:
        return []
    try:
        content = _chat(
            SEARCH_QUERY_SYSTEM,
            f"Script: {script}\nTimed Captions: {timed_captions}",
            cfg,
            temperature=0.7,
        )
        content = content.replace("```json", "").replace("```", "").strip()
        data = json.loads(content)
        return [[[float(a), float(b)], list(kws)] for (a, b), kws in data]
    except Exception:  # noqa: BLE001 - offline fallback below
        # Fallback: chunk captions into ~3s windows, keywords from the words.
        queries = []
        end = timed_captions[-1][0][1]
        t = 0.0
        while t < end:
            t2 = min(t + 3.0, end)
            words = [
                text
                for (a, b), text in timed_captions
                if a < t2 and b > t
            ]
            keywords = [" ".join(words).strip() or script[:40]]
            queries.append([[t, t2], keywords[:3]])
            t = t2
        return queries
