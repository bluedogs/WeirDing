"""Qwen3-TTS engine wrapper for WeirDing.

Manages model lifecycle (load / unload) and exposes high-level methods
for voice cloning and voice design generation.

Supports CUDA (NVIDIA), MPS (Apple Silicon), and CPU backends.
"""
from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Optional

import numpy as np

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def _detect_device(requested: str) -> str:
    """Resolve device string to an available backend.

    Args:
        requested: ``"auto"``, ``"cuda"``, ``"mps"``, or ``"cpu"``.

    Returns:
        Concrete device string (e.g. ``"cuda:0"``, ``"mps"``, ``"cpu"``).
    """
    import torch

    if requested == "auto":
        if torch.cuda.is_available():
            return "cuda:0"
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return "mps"
        return "cpu"
    if requested == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA requested but not available.")
        return "cuda:0"
    if requested == "mps":
        if not (hasattr(torch.backends, "mps") and torch.backends.mps.is_available()):
            raise RuntimeError("MPS requested but not available.")
        return "mps"
    return "cpu"


class TTSEngine:
    """Wraps Qwen3-TTS model loading and inference.

    Typical usage::

        engine = TTSEngine()
        engine.load("auto", device="auto")
        wav, sr = engine.generate_design("Hello world", "A calm female voice.")
        engine.unload()
    """

    def __init__(self) -> None:
        self._clone_model = None
        self._design_model = None
        self._device: str = "cpu"
        self._size: Optional[str] = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def load(self, size: str = "auto", device: str = "auto") -> None:
        """Load both clone and design models.

        Args:
            size: ``"large"`` (1.7B), ``"small"`` (0.6B), or ``"auto"``
                  which picks large when >= 8 GB VRAM is available (CUDA only;
                  MPS and CPU default to small).
            device: ``"auto"``, ``"cuda"``, ``"mps"``, or ``"cpu"``.
        """
        import torch
        from qwen_tts import Qwen3TTSModel

        self._device = _detect_device(device)
        logger.info("=== TTSEngine.load() called ===")
        logger.info(f"  device: {self._device}")

        # Pick dtype: bfloat16 only on CUDA; float32 for MPS/CPU
        is_cuda = self._device.startswith("cuda")
        dtype = torch.bfloat16 if is_cuda else torch.float32

        # Extra kwargs for from_pretrained
        extra_kwargs: dict = {}
        if self._device == "mps":
            # FlashAttention2 is unavailable on MPS
            extra_kwargs["attn_implementation"] = "sdpa"

        # Auto-detect model size
        if size == "auto":
            if is_cuda:
                props = torch.cuda.get_device_properties(0)
                vram_gb = getattr(props, "total_mem", None) or props.total_memory
                vram_gb /= 1024 ** 3
                use_large = vram_gb >= 8
                logger.info(f"  Auto-detected VRAM: {vram_gb:.2f} GB")
            else:
                # MPS/CPU: default to small — user can override with WEIRDING_MODEL_SIZE=large
                use_large = False
                logger.info("  Non-CUDA device — defaulting to small model")
        else:
            use_large = size == "large"

        self._size = "large" if use_large else "small"
        logger.info(f"  Selected model size: {self._size}")
        logger.info(f"  dtype: {dtype}")

        clone_name = (
            "Qwen/Qwen3-TTS-12Hz-1.7B-Base" if use_large
            else "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
        )
        # VoiceDesign model only exists at 1.7B size; 0.6B has no equivalent
        design_name = "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign" if use_large else None

        logger.info(f"  Loading clone model: {clone_name}")
        self._clone_model = Qwen3TTSModel.from_pretrained(
            clone_name, device_map=self._device, dtype=dtype, **extra_kwargs,
        )
        logger.info("  Clone model loaded successfully")

        if design_name:
            logger.info(f"  Loading design model: {design_name}")
            self._design_model = Qwen3TTSModel.from_pretrained(
                design_name, device_map=self._device, dtype=dtype, **extra_kwargs,
            )
            logger.info("  Design model loaded successfully")
        else:
            self._design_model = None
            logger.info("  Design model skipped (not available at 0.6B size)")

    def unload(self) -> None:
        """Free GPU memory by deleting loaded models."""
        import torch

        del self._clone_model
        del self._design_model
        self._clone_model = None
        self._design_model = None
        self._size = None

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            torch.mps.empty_cache()

    @property
    def is_loaded(self) -> bool:
        return self._clone_model is not None

    @property
    def device(self) -> str:
        return self._device

    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------

    def generate_clone(
        self,
        text: str,
        ref_audio_path: str | Path,
        ref_text: str,
        language: str = "English",
    ) -> tuple[np.ndarray, int]:
        """Generate speech by cloning a reference voice.

        Args:
            text: The text to synthesise.
            ref_audio_path: Path to the reference WAV file.
            ref_text: Transcript of the reference audio.
            language: Language tag (default ``"English"``).

        Returns:
            Tuple of (wav_array, sample_rate).
        """
        logger.info("=== TTSEngine.generate_clone() called ===")
        logger.info(f"  text length: {len(text)} chars")
        logger.info(f"  ref_audio_path: {ref_audio_path}")
        logger.info(f"  ref_text length: {len(ref_text)} chars")
        logger.info(f"  language: {language}")

        if self._clone_model is None:
            logger.error("  Clone model is None!")
            raise RuntimeError("Models not loaded. Call load() first.")

        logger.info(f"  Creating voice clone prompt from audio file...")
        # Pass file path directly - library will load it internally
        voice_clone_prompt = self._clone_model.create_voice_clone_prompt(
            ref_audio=str(ref_audio_path),
            ref_text=ref_text,
        )
        logger.info(f"  Voice clone prompt created")

        logger.info(f"  Generating speech...")
        wavs, sr = self._clone_model.generate_voice_clone(
            text=text,
            language=language,
            voice_clone_prompt=voice_clone_prompt,
        )
        logger.info(f"  Speech generated: {len(wavs[0])} samples @ {sr} Hz")
        return wavs[0], sr

    def create_clone_prompt(
        self,
        ref_audio_path: str | Path,
        ref_text: str,
    ):
        """Build a voice clone prompt once for reuse across many chunks.

        This is the expensive per-voice GPU operation. Call it once before
        the chunk loop, then pass the result to generate_clone_with_prompt().

        Args:
            ref_audio_path: Path to the reference WAV file.
            ref_text: Transcript of the reference audio.

        Returns:
            A voice_clone_prompt object (opaque, pass to generate_clone_with_prompt).
        """
        if self._clone_model is None:
            raise RuntimeError("Models not loaded. Call load() first.")
        logger.info("Building voice clone prompt (one-time operation)...")
        prompt = self._clone_model.create_voice_clone_prompt(
            ref_audio=str(ref_audio_path),
            ref_text=ref_text,
        )
        logger.info("Voice clone prompt built successfully")
        return prompt

    def generate_clone_with_prompt(
        self,
        text: str,
        voice_clone_prompt,
        language: str = "English",
    ) -> tuple[np.ndarray, int]:
        """Generate speech using a pre-built voice clone prompt.

        Faster than generate_clone() for repeated calls because the
        expensive prompt creation is skipped.

        Args:
            text: The text to synthesise.
            voice_clone_prompt: Pre-built prompt from create_clone_prompt().
            language: Language tag (default ``"English"``).

        Returns:
            Tuple of (wav_array, sample_rate).
        """
        if self._clone_model is None:
            raise RuntimeError("Models not loaded. Call load() first.")
        logger.info(f"generate_clone_with_prompt: {len(text)} chars")
        wavs, sr = self._clone_model.generate_voice_clone(
            text=text,
            language=language,
            voice_clone_prompt=voice_clone_prompt,
        )
        logger.info(f"  Speech generated: {len(wavs[0])} samples @ {sr} Hz")
        return wavs[0], sr

    def generate_design(
        self,
        text: str,
        voice_description: str,
        language: str = "English",
    ) -> tuple[np.ndarray, int]:
        """Generate speech from a text voice description.

        Args:
            text: The text to synthesise.
            voice_description: Natural-language description of the desired voice.
            language: Language tag (default ``"English"``).

        Returns:
            Tuple of (wav_array, sample_rate).
        """
        logger.info("=== TTSEngine.generate_design() called ===")
        logger.info(f"  text length: {len(text)} chars")
        logger.info(f"  voice_description: {voice_description[:100]}...")
        logger.info(f"  language: {language}")

        if self._design_model is None:
            logger.error("  Design model is None!")
            raise RuntimeError("Models not loaded. Call load() first.")

        logger.info(f"  Generating speech...")
        wavs, sr = self._design_model.generate_voice_design(
            text=text,
            instruct=voice_description,  # API changed: voice_description → instruct
            language=language,
        )
        logger.info(f"  Speech generated: {len(wavs[0])} samples @ {sr} Hz")
        return wavs[0], sr

    def generate_to_file(
        self,
        text: str,
        output_path: Path,
        *,
        voice_description: str | None = None,
        ref_audio_path: str | Path | None = None,
        ref_text: str | None = None,
        language: str = "English",
    ) -> Path:
        """Generate speech and write directly to a WAV file.

        Uses voice design if *voice_description* is provided, otherwise
        falls back to voice cloning (which requires *ref_audio_path* and
        *ref_text*).

        Args:
            text: Text to synthesise.
            output_path: Destination WAV path.
            voice_description: Voice description for design mode.
            ref_audio_path: Reference audio for clone mode.
            ref_text: Reference transcript for clone mode.
            language: Language tag.

        Returns:
            The *output_path* written.
        """
        import soundfile as sf

        if voice_description:
            wav, sr = self.generate_design(text, voice_description, language)
        elif ref_audio_path and ref_text:
            wav, sr = self.generate_clone(text, ref_audio_path, ref_text, language)
        else:
            raise ValueError(
                "Provide either voice_description (design) or "
                "ref_audio_path + ref_text (clone)."
            )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(output_path), wav, sr)
        return output_path
