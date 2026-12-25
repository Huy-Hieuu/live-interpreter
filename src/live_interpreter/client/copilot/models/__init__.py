"""Text models behind one small interface; the only place where call text can leave the Mac."""

from .base import ModelError, ModelRequest, OnText, TextModel

__all__ = ["ModelError", "ModelRequest", "OnText", "TextModel"]
