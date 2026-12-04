"""Validate browser forms and store them in the local inbox."""

from expose_api import RedirectResponse
from prettynb_web.native_requests import ApplicationRequest as Request

import re
from dataclasses import dataclass
from typing import Annotated

from enforce_type import Length, TypePlan, ValidationError, compile_type

from prettynb_web.api.forms import save_submission
from prettynb_web.views import home


EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True, slots=True)
class ContactFields:
    email_address: Annotated[str, Length(min=1, max=254)]
    email_message: Annotated[str, Length(min=1, max=5000)]

    def __post_init__(self):
        email = self.email_address.strip()
        message = self.email_message.strip()
        if not EMAIL_PATTERN.fullmatch(email) or not message:
            raise ValueError("Enter a valid email address and message")
        object.__setattr__(self, "email_address", email)
        object.__setattr__(self, "email_message", message)


@dataclass(frozen=True)
class FormDefinition:
    schema: TypePlan
    template: str
    success_path: str
    error_message: str


FORMS = {
    "contact": FormDefinition(
        compile_type(ContactFields),
        "home/contact.html",
        "/contact?sent=1",
        "Enter a valid email address and a message of up to 5000 characters.",
    ),
}


async def submit_form(request: Request, form_name: str):
    definition = FORMS.get(form_name)
    if definition is None:
        return home.templates.TemplateResponse(
            request,
            "shared/404.html",
            {**await home.get_template_content(request, page_title="Page not found"), "unavailable_content": form_name},
            status=404,
        )

    try:
        fields = definition.schema.load(dict(await request.form()))
    except ValidationError:
        content = await home.get_template_content(request, page_title="Contact")
        content["form_error"] = definition.error_message
        return home.templates.TemplateResponse(
            request, definition.template, content, status=422
        )

    await save_submission(form_name, definition.schema.dump(fields))
    return RedirectResponse(request.scope.get("root_path", "") + definition.success_path, status=303)
