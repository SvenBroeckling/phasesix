from django import apps

from apps.homebrew.models import HomebrewModel


def get_all_models():
    return apps.apps.get_models()


def get_homebrew_models():
    return [model for model in get_all_models() if HomebrewModel in model.__mro__]


def get_models_with_translations():
    return [
        model
        for model in get_all_models()
        if getattr(model._meta, "translatable_fields", None) is not None
    ]


def get_homebrew_model(model_name):
    for model in get_homebrew_models():
        if model.__name__ == model_name:
            return model
    return None
