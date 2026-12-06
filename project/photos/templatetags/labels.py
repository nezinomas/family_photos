"""A photo's number as the site writes it, for a template given only the number."""

from django import template

from .. import numbers

register = template.Library()


@register.filter
def label(number: int) -> str:
    return numbers.label(number)
