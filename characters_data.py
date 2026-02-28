"""
Shared Character Definitions for Qwen3-TTS

This module contains character voice profiles used by both GPU and MLX scripts.
No framework-specific imports (torch, mlx) to ensure cross-compatibility.
"""

from dataclasses import dataclass


@dataclass
class Character:
    """Character voice profile for TTS generation."""
    name: str
    voice_description: str
    emotional_range: list[str]
    speaking_style: str
    ref_audio_path: str
    ref_text: str


# Character voice profiles extracted from Ephergent character markdown files
CHARACTERS: dict[str, Character] = {
    "arc": Character(
        name="ARC",
        voice_description=(
            "Mid-range male voice, measured and precise with stoic British formality. "
            "Butler-like composure with occasional subtle emotional breaks. "
            "Dry wit delivered through understatement. Formal, refined articulation."
        ),
        emotional_range=["politely bewildered", "dry wit", "quiet concern", "understated terror"],
        speaking_style="Formal address, British idioms, espresso metaphors for emotions",
        ref_audio_path="ephergent_voices/arc.wav",
        ref_text=(
            "Miss Paradox, I do believe reality is experiencing what one might call "
            "an existential crisis. Most inconvenient. I've prepared your espresso "
            "precisely as preferred, though I confess I'm uncertain whether I did so "
            "because you need it, or because I need to provide it."
        ),
    ),
    "baron": Character(
        name="Baron Klaus von Gnomendorf",
        voice_description=(
            "Deep, resonant baritone voice. Pompous and grandiose with Germanic/Austrian "
            "aristocratic accent. Commanding presence despite comedic context. "
            "Self-important delivery with elaborate vocabulary."
        ),
        emotional_range=["pompous pride", "sputtering indignation", "maniacal glee", "frustrated"],
        speaking_style="Military tactical language applied to gardening, verbose monologues",
        ref_audio_path="ephergent_voices/baron.wav",
        ref_text=(
            "Fellow operatives! I have identified a critical weakness in this dimensional "
            "crisis. The enemy has failed to consider proper lawn maintenance! Today's "
            "victory proves that superior intellect and garden management can triumph "
            "over chaos itself. The Grand Gnome Hegemony grows ever closer to reality!"
        ),
    ),
    "clive": Character(
        name="Clive Stapler",
        voice_description=(
            "Gravelly, world-weary male voice. Classic 1940s American noir detective tone. "
            "Weathered and cynical, carrying the weight of 90 years of experience. "
            "Hard-boiled delivery with dark humor."
        ),
        emotional_range=["cynical", "world-weary", "darkly humorous", "grieving"],
        speaking_style="Noir detective narration, office supply metaphors, short punchy observations",
        ref_audio_path="ephergent_voices/clive.wav",
        ref_text=(
            "I've seen it all, kid. From paperclip shortages to reality audits. "
            "The old gumshoe always said: trust the patterns, not the promises. "
            "Word on the desk is, The Board's been measuring smiles again. "
            "It's Corporate Corp wearing a different tie."
        ),
    ),
    "glitch": Character(
        name="Zephyr Glitch",
        voice_description=(
            "Higher energy youthful male voice, 21 years old. Manic and enthusiastic "
            "with modern American accent. Fast-paced delivery with underlying emotional "
            "strain from grief. Tech-speak patterns."
        ),
        emotional_range=["manic enthusiasm", "nervous energy", "grief-tinged hope", "excited"],
        speaking_style="Rapid-fire tech jargon, coding metaphors for emotions, verbal tangents",
        ref_audio_path="ephergent_voices/glitch.wav",
        ref_text=(
            "Okay, so reality just kernel panicked, and I'm pretty sure the error "
            "message is in ancient Sumerian, which is both terrifying and kind of cool? "
            "Bugs aren't failures, they're features. Glitches make us human."
        ),
    ),
    "kai": Character(
        name="Om Kai",
        voice_description=(
            "Low to mid-range male voice, grounded and serene. Gentle and wise tone "
            "with calm, measured delivery. Contemplative and unhurried pacing. "
            "Slight Eastern philosophical quality."
        ),
        emotional_range=["serene acceptance", "gentle wisdom", "patient compassion", "quiet struggle"],
        speaking_style="Buddhist metaphors, quantum physics analogies, measured breathing room between thoughts",
        ref_audio_path="ephergent_voices/kai.wav",
        ref_text=(
            "The dimensional fluctuations mirror the breath, chaotic on surface, "
            "following deeper patterns of interdependence. True balance isn't absence "
            "of chaos, it's full acceptance of it. Stay balanced. Stay compassionate. "
            "Stay imperfect."
        ),
    ),
    "lumina": Character(
        name="Luminara Usha",
        voice_description=(
            "Mid-range female voice, professional and precise. Calm observer tone "
            "with clear, neutral articulation. Measured and deliberate delivery "
            "with emerging emotional honesty."
        ),
        emotional_range=["professional calm", "quiet determination", "emerging vulnerability", "defiant"],
        speaking_style="Photography technical language, framing scenes like photographs, matter-of-fact",
        ref_audio_path="ephergent_voices/lumina.wav",
        ref_text=(
            "My light meter indicates impossibility. Standard Tuesday reading. "
            "Every photo I take is an act of defiance against forgetting. "
            "The Board wants to erase history; I'm making it permanent."
        ),
    ),
    "meatball": Character(
        name="Meatball",
        voice_description=(
            "Deep, friendly male voice with enthusiastic energy. Earnest and simple "
            "delivery, lovable and warm. Occasional intimidating shift when protective. "
            "Unpretentious and straightforward."
        ),
        emotional_range=["enthusiastic joy", "earnest concern", "protective intimidation", "confused but helpful"],
        speaking_style="Simple direct sentences, always mentions meatballs, literal interpretation of metaphors",
        ref_audio_path="ephergent_voices/meatball.wav",
        ref_text=(
            "Woof! I like meatballs! Is someone in trouble? I don't understand "
            "interdimensional physics, but you seem worried. I like meatballs. "
            "Can I help by sitting on something?"
        ),
    ),
    "nano": Character(
        name="Nano",
        voice_description=(
            "Mid-range female voice, 25 years old. Cryptic and pragmatic with "
            "street-smart edge. Glitchy quality with sudden starts and stops. "
            "Transactional and fragmented delivery."
        ),
        emotional_range=["cryptic detachment", "street-smart cynicism", "transactional", "mysterious"],
        speaking_style="Cryptic bursts, fragmented sentences, mentions CLX currency, appears/disappears",
        ref_audio_path="ephergent_voices/nano.wav",
        ref_text=(
            "Got the data you wanted. Cost you CLX. Reality's expensive these days, "
            "especially on Tuesdays. Don't trust the probability streams. "
            "They're corrupted. Nano out."
        ),
    ),
    "nocturne": Character(
        name="Nocturne Aesthete",
        voice_description=(
            "Low to mid-range voice, elegant and melancholic. Baroque eloquence with "
            "old-world aristocratic quality. Refined and beautiful language, "
            "dripping with cultivated ennui."
        ),
        emotional_range=["refined melancholy", "elegant disdain", "exquisite sensitivity", "cultivated ennui"],
        speaking_style="Baroque elaborate language, artistic criticism metaphors, archaic vocabulary",
        ref_audio_path="ephergent_voices/nocturne.wav",
        ref_text=(
            "One observes this dimensional disturbance with the eye of a critic. "
            "The composition is chaotic, the emotional resonance crude. "
            "Our carefully cultivated ennui, refined near the great condensers, "
            "is an art form. Raw despair is simply vulgar."
        ),
    ),
    "pixel": Character(
        name="Pixel Paradox",
        voice_description=(
            "Mid-range female voice, conversational and authentic. Casual with "
            "urgency and snark, modern American accent. Raw and imperfect delivery "
            "like talking to a friend over coffee."
        ),
        emotional_range=["snarky exhaustion", "authentic confusion", "protective determination", "raw honesty"],
        speaking_style="Friend-catching-you-up energy, tangents, corporate-burnout snark, meta-awareness",
        ref_audio_path="ephergent_voices/pixel.wav",
        ref_text=(
            "Okay, so you're not gonna believe what happened. I'm just trying to "
            "enjoy my interdimensional coffee when reality decides to kernel panic. "
            "Stay weird, keep your phase-shifters calibrated."
        ),
    ),
}
