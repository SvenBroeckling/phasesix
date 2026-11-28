# Modals and Sidebars

Modals and Sidebars are used to display information in a modal or sidebar. They are implemented as a set of data attribute configurations and Javascript events.

They have interoperability with HTMX, Bootstrap Modals and Bootstrap Offcanvas. All fetched content is processed by HTMX, so HTMX events work well.

## Forms

Forms can be marked as `fetch()` forms by specifying the data attribute `data-fetch-form="true"`. At that moment, a
central event handler (in `modals_sidebars/js/fetch_form.js`) intercepts the submit event, sends the form via `fetch()`,
and acts according to the response of a Django `UpdateView`, `FormView` or similar.

To implement a fetch form, the following steps are required:

* The surrounding container into which the form is loaded must have the CSS class `.fetch-form-container`. **Modal** and
  **Sidebar** have this container automatically.
* The `form` itself must have a valid `action` set to a Django `UpdateView` or comparable.
* The `form` must contain a `{% csrf_token %}` as usual.
* Optionally, `data-fetch-form-close="sidebar|modal|all"` can be used to control whether the Modal and/or Sidebar should
  be closed in case of success.
* If the `form` contains a spinner with the class `form-submit-spinner` anywhere within it, it will be automatically
  displayed while `fetch()` is running.

When these prerequisites are met, the top-level *Submit* handler automatically intercepts the submit and sends the data
via `fetch()`.

A response that is no redirect, typically the form rendered again with error messages, is loaded into the
`.fetch-form-container` element closest to the `form` and processed by HTMX, so `hx-*` attributes in it keep working. A redirect (Django's `success_url`) counts as success and is not
followed: nothing is rendered, and `data-fetch-form-close` and `data-fetch-form-event-after` apply.

With `data-fetch-form-follow-redirect="true"` the form follows the redirect instead and loads the page it leads to into
the container (processed by HTMX), then dispatches `data-fetch-form-event-after`. Use it when the success page itself is
the confirmation, such as a modal that replaces its form with a success message. `data-fetch-form-close` does not apply
then. A followed redirect counts as success only when it ends on this site with a 2xx response and not on the login page
(`data-login-url` on `<body>`, so an expired session is not shown as a success). Anything else takes the error path: the
response is rendered and `fetch-form:error` dispatched.

After a response is rendered into the container (the form with its errors, or the page a followed redirect leads to),
the element with `autofocus` in it, if any, gets the focus, so keyboard users stay where the response puts them.

Every fetch form is sent with `mode: "same-origin"`. When the request fails (network error, or a redirect off the site),
the submit button is enabled again and `fetch-form:error` is dispatched.

After the response arrives, the `form` itself dispatches a bubbling `fetch-form:success` (redirect) or
`fetch-form:error` (any other response) event, so components can react to the result of one specific form.

### htmx forms that lead to another page

A fetch form never sends the browser elsewhere: a followed redirect is rendered into the container. When a modal
form's success should open a new page (e.g. "New master plot" on the curators desk opens the new master's editor),
make it an htmx form instead: `hx-post` to the view, `hx-target="this"`, `hx-swap="outerHTML"`. Fetched modal content
is processed by htmx, and `<body>` carries the CSRF header for htmx requests. The view re-renders the form (200) on
errors and answers success with `django_htmx.http.HttpResponseClientRedirect(url)` (`HX-Redirect`), so htmx loads
`url` as a full page; requests without htmx get a normal redirect.

### Budgets in the object modal

The searchable object modal (`portal/_searchable_object_card_list.html`) shows what the character can spend when the
`CharacterObject` in `apps/characters/character_objects.py` returns a `Budget` from `get_budget()` and prices objects
with `get_cost()` (reputation for templates, money for gear, spell points for spells). Cards the character cannot
afford get `is-unaffordable`. `js/object_modal.js` blocks submits of spending forms on those cards with visual
feedback and lowers the shown budget after each `fetch-form:success`. A spending form is one whose `action` input
(default `add`) equals `Budget.spend_action`, so free "add" forms next to "buy" forms stay usable.
Every successful add or buy on a card, with or without a budget, plays a short "added"/"bought" stamp on the card
and keeps a `×N` tally of what was added while the modal is open.
Types a character can have only once (templates, quirks, languages, recipes) return the ids it already has from
`get_owned_ids()`. Those cards get `is-owned`, adding them again is blocked in the browser and refused by the view, and a
card becomes `is-owned` as soon as it was added.

### Example

```html

<form
    data-fetch-form="true"
    data-fetch-form-close="all"
    data-fetch-form-event-after="modal-hide"
    data-fetch-form-event-on-render="toast-show,header-blink"
    action="{% url 'myapp:object_update' pk=object.id %}"
    method="post">
    {% csrf_token %}
    {{ form.media }}

    {% bootstrap_form form layout="floating" %}
    <button type="submit" class="btn btn-primary">
        <span class="form-submit-spinner spinner-border spinner-border-sm d-none" role="status"
              aria-hidden="true"></span>
        {% trans "Save" %}
    </button>
</form>
```

## Modals

A central modal is added to the base template, which can be triggered via `data-` attributes. To open the modal on a link or button, it is sufficient to specify `data-modal-url="url"`. Additionally, some options are available.

To add the modal to the base template, the template tag `{% site_modal %}` can be used.

```html
{% load modals_sidebars %}
{% site_modal%}
```

### Data Attribute

* `data-modal-url`: **Required** This URL is fetched via `fetch()` with the method GET.
* `data-modal-title`: Gives a title to the modal.
* `data-modal-body`: If set, the given content is copied as the first content in the modal.
* `data-modal-body-from-id`: If set to an HTML ID (`#mytemplate`), the content of this element is copied into the modal.
* `data-modal-refresh-after`: If set to "true", the current page is reloaded after closing the modal.
* `data-modal-event-after`: A comma separated list of event names to be dispatched from `document` after the modal is closed.
* `data-modal-event-show`:  A comma separated list of event names to be dispatched from `document` after the modal is shown.
* `data-modal-iframe="true"`: If set, the content of the modal is loaded into an `iframe` and **not** via `fetch()`.
* `data-modal-size-class`: Set the Bootstrap CSS class to the modal. Options are `modal-sm`, `modal-lg`, `modal-xl` and `modal-fullscreen`
* `data-modal-confirm-close`: If set to "true", the modal is closed only after a confirmation prompt is accepted via `confirm()`.
* `modal-auto-show-query-string`: If this query string parameter is present, the modal is automatically opened when the query string parameter is present in the URL.

### Events

The following events can be dispatched via Javascript to influence the modal:

* `modal-hide`: The modal is hidden and cleared.
* `modal-show`: The modal is shown with the current content.
* `modal-fetch-and-show`: A URL is fetched via GET and shown in the modal. The event must be a `CustomEvent` with the same `detail` object as the data set in the HTML (data-modal-url is mapped to modalUrl).

A modal opened from the sidebar usually closes it (`data-modal-event-show="sidebar-right-hide"`). When the sidebar is
gone and the focus is not in the open modal, the modal takes the focus (and its focus trap) back, so Escape and Tab
work in it.

### Confirmation modals

A destructive action that needs more than `data-action-trigger-confirm` (e.g. removing a template from a character,
`characters/modals/remove_template.html`) opens a modal of its own: a view renders what the action does, a Cancel
button (`data-bs-dismiss="modal"`) comes first, and the danger button names the action and carries the
`data-action-trigger-*` request with `modal-hide` in its `data-action-trigger-event-after`. The modal, not the danger
button, has the focus.

### Examples

Trigger a modal via HTML

```html

<button
    class="btn btn-outline-primary"
    type="button"
    data-modal-url="{% url 'my_app:object_update' pk=object.id %}"
    data-modal-title="{% trans 'PDF Preview - Object' %}"
    data-modal-body-from-id="#modal-pdf-loading-body">

    <template id="modal-pdf-loading-body">
        <div class="flex-centered h-100 w-100">
            <i class="fa fa-file-pdf"></i>
        </div>
    </template>
```

Trigger a modal via JavaScript

```javascript
    document.dispatchEvent(
    new CustomEvent('modal-fetch-and-show', {
        detail: {
            modalTitle: fetchAfterTitle,
            modalUrl: fetchAfter
        }
    })
)
```

## Sidebar

The sidebar behaves similar to the modal and offers the same mechanisms. The sidebar uses a Bootstrap `Offcanvas`
element, but there is currently only a `SidebarRight` known. A sidebar on the left side does not yet exist.

### Data Attribute

* `data-sidebar-right-url`:  **Required** This URL is fetched via `fetch()` with the method GET. A click on a link
  (`a[href]`) inside the trigger, such as a wiki link in a note card, follows the link instead.
* `data-sidebar-right-title`: Gives a title to the sidebar.
* `data-sidebar-right-body`: If set, the given content is copied as the first content in the sidebar.
* `data-sidebar-right-body-from-id`: If set to an HTML ID (`#mytemplate`), the content of this element is copied into the sidebar.
* `data-sidebar-right-iframe="true"`: If set, the content of the sidebar is loaded into an `iframe` and **not** via `fetch()`.
  A fetched sidebar may also contain its own `iframe` (the curators' desk master plot sidebar embeds the table's
  character panel; the campaign page shows it inline since CS1a). A page in such an iframe that posts `{type: "table-panel-key", key: "Escape"}` (`table/js/panel_embed.js`)
  closes the sidebar. One that posts `{type: "table-panel-portrait", modal: {modalUrl, modalTitle, modalSizeClass}}`
  (the panel's portrait button) opens that URL in the site modal of the page, as `modal-fetch-and-show` would; only a
  URL on this site (same origin) is accepted.
* `data-sidebar-right-size-class`: A class for the sidebar element that sets its width (e.g.
  `sidebar-right-character`, the width of the character panel). It is set before the content arrives, so the
  sidebar keeps its width while it loads; the next trigger replaces it.
* `data-sidebar-right-event-show`:  A comma separated list of event names to be dispatched from `document` after the sidebar is shown.
* `data-sidebar-right-event-after`: A comma separated list of event names to be dispatched from `document` after the sidebar is closed.

### The stack

The sidebar is a stack. A trigger **inside the open sidebar** (a skill or shadow in the GM's character panel) does
not replace it: the current sidebar stays in the page, hidden and `inert`, and the new one shows on top. Each level
is a `.sidebar-right-level` (also a `.fetch-form-container`, so a form renders its answer into its own level) in the
body.

* The header's back button (`[data-sidebar-right-back]`, labelled "Back to <parent title>") shows while a parent
  exists and goes back one level. The browser's back button does the same: every pushed level is one history entry.
* Back shows the parent at once as it was: what was opened in it (the panel's sections), its scroll position, and
  the focus on the control that opened the child. It is not fetched again: htmx refreshes still reach a hidden
  parent (a roll in the child dispatches `refresh-character-*`, which the panel's sections listen to).
* `sidebar-right-hide` while stacked goes back one level (and still dispatches the child's
  `data-sidebar-right-event-after`): an action that ends a sidebar (a roll, a saved form with
  `data-fetch-form-close="sidebar"`) returns to where it was opened. With a modal open (a modal opened from the
  sidebar, `data-modal-event-show="sidebar-right-hide"`) it closes the whole sidebar as before, so the offcanvas'
  and the modal's focus traps never compete.
* Closing (✕, Escape, the backdrop), a trigger outside the sidebar or `sidebar-right-fetch-and-show` ends the whole
  stack; its history entries are dropped.
* On push the focus goes to the sidebar (its title names the new level), so Escape and Tab keep working.

### Loading

A trigger empties the sidebar at once, so the previous sidebar's content never shows under the new title, and
only the answer to the latest trigger fills it. While a fetch runs, the body has `aria-busy` and the class
`sidebar-right-loading`: a spinner fades in, and on `sidebar-right-refresh` the old content dims, both only after
150 ms, so a fast answer shows neither. Iframes in the new content stay invisible (`sidebar-right-frame-pending`,
with the spinner) until their page has loaded and its fonts are ready, at most 8 seconds.

### Events

The following events can be dispatched in Javascript to influence the sidebar:

* `sidebar-right-hide`: The sidebar is hidden; while stacked, it goes back one level instead (see "The stack").
* `sidebar-right-show`: The sidebar is shown with the current content.
* `sidebar-right-refresh`: The most recent URL is fetched again; the current content stays until the answer is there.
* `sidebar-right-fetch-and-show`:  A URL is fetched via GET and shown in the sidebar. The event must be a `CustomEvent` with the same `detail` object as the data set in the HTML (data-sidebar-right-url is mapped to sidebarRightUrl).

### Examples


Trigger a sidebar via HTML

```html

<button
    data-sidebar-title="Edit"
    data-sidebar-url="{% url 'my_app:object_update' pk=object.id %}"
    class="btn btn-outline-primary btn-sm d-inline-flex align-items-center">
    <i class="fa fa-pencil"></i>
    <span class="ms-2">Edit</span>
</button>
```

Trigger a sidebar via JavaScript

```javascript
    document.dispatchEvent(
    new CustomEvent('sidebar-right-fetch-and-show', {
        detail: {
            sidebarTitle: fetchAfterTitle,
            sidebarUrl: fetchAfter
        }
    })
```

## Action Triggers

Often you want to trigger an asyncronous request via POST with information contained in the URL. **Action Triggers** allow
this by using custom `data-` attributes in the HTML. To convert an element into a post trigger, the data attribute
`data-action-trigger="true"` must be set.

The default event of the element is disabled in this case.

### Data Attributes

* `data-action-trigger-url`: **Required** This URL is fetched via `fetch()` with the method POST.
* `data-action-trigger-method`: The HTTP method to use, defaults to `POST`.
* `data-action-trigger-confirm`: If set, the request is sent only after this question is accepted via `confirm()`.
* `data-action-trigger-event-type`: When to trigger, defaults to `click`. Can be set to `change`.
* `data-action-trigger-event-after`: If set to a name, a CustomEvent with the given name from `document` is dispatched, once the post request is sent. If set to a comma separated list of event names, each event is dispatched after the modal is closed.

When the request fails with an error response, `action-trigger:error` is dispatched on `document` with
`detail: {trigger, status, data}`; `data` is the parsed JSON body (for example `{"error": "<message>"}`) or null.

### Events

Action Triggers have no event listeners.

### Example


An example for a post trigger from the cart. The `POST` view deletes a position from a cart.

```html
    <a data-action-trigger-url="{% url 'shop:cart_delete_position' cart_position_pk=position.id %}"
       data-action-trigger-event-type="change"
       data-action-trigger-method="DELETE"
       data-action-trigger-event-after="refresh-cart"
       class="btn btn-outline-danger btn-sm d-inline-flex align-items-center">
         <i class="fa fa-trash"></i>
         <span class="ms-2">Delete</span>
    </a>
```


## Inline Editing

`modals_sidebars/js/inline_edit.js` edits one field of an object where it is shown, without a form or an edit mode.
A region marked with `data-inline-edit` holds the raw value in a `<template>` and the rendered value in a display
element. A click on the region (or Enter/F2 while it has focus) replaces the display with an editor for the raw value:
an `input` for single-line fields, an auto-growing `textarea` for multiline ones. Clicks on links and buttons in the
rendered text, and selecting text, do not start editing. Regions without a `tabindex` get `tabindex="0"`.

While the editor is open:

* The text saves itself about a second after the last keystroke. The editor stays open, keeps focus, caret and
  selection; the hidden display and raw template are updated in the background.
* Blur and Ctrl+Enter (Enter in a single-line field) save at once, cancel the waiting autosave and close the editor.
  A blurred editor that got focus back while its save ran stays open.
* Escape restores the text the editor was opened with. If an autosave changed the field meanwhile, that text is
  saved back first; then the editor closes.
* Saves of one field never run in parallel. Typing during a save queues one follow-up save with the latest text, and
  nothing is sent when the server already has the text.
* Hiding or leaving the page (`visibilitychange`, `pagehide`) sends waiting saves at once with `keepalive`, so closing
  the tab right after typing keeps the text.
* A status line (`.inline-edit-line`, `aria-live="polite"`, the editor's `aria-describedby`) below the editor shows
  "Unsaved changes…", "Saving…", "Saved" or, when idle, the hint "Saves automatically · Esc restores the previous
  text". An error replaces it and stays until the next successful save.

```html
<div data-inline-edit
     data-inline-edit-url="{% url 'plots:inline_plot_element_field' pk=element.id %}"
     data-inline-edit-field="player_summary"
     data-inline-edit-multiline="true"
     data-inline-edit-placeholder="{% trans 'Add player summary…' %}"
     data-inline-edit-event-after="refresh-plot-register"
     data-inline-edit-label="{% trans 'Player summary' %}">
  <template data-inline-edit-raw>{{ element.player_summary|default_if_none:"" }}</template>
  <div data-inline-edit-display>{% if element.player_summary %}{{ element.player_summary|phasesix_markup }}{% endif %}</div>
</div>
```

### Data Attributes

* `data-inline-edit`: **Required** Marks the region.
* `data-inline-edit-url`: **Required** The field endpoint, called with POST.
* `data-inline-edit-field`: **Required** The name of the field, sent as `field`.
* `data-inline-edit-multiline="true"`: Edit with a `textarea`; without it, a single-line `input` (its value is trimmed).
* `data-inline-edit-placeholder`: Shown (through CSS) while the display element is empty, and as the editor's
  placeholder. Render the display element without any whitespace when the value is empty so `:empty` matches.
* `data-inline-edit-label`: The `aria-label` of the editor.
* `data-inline-edit-event-after`: A comma separated list of event names dispatched from `document` after a save.
* `data-inline-edit-auto`: The region holds its own control (`select`, `select multiple`, `input type="file"`) and saves
  it on `change`. A `[data-inline-edit-clear]` button inside it saves an empty value (e.g. to remove an image).

### Requests and responses

The request is a POST with `field=<name>&value=<raw value>` and the `X-CSRFToken` header from
`document.body.dataset.csrfToken`; nothing is sent when the value did not change. A multi-select sends one `value` per
selected option, a file input sends a multipart request with the file as `value`.

* `200 {"value": "<raw>", "html": "<rendered>"}`: The display element gets `html`, the template gets `value`, and the
  region dispatches a bubbling `inline-edit:saved` event (`detail: {field, data}`) before the
  `data-inline-edit-event-after` events, once per save (autosaves included).
* `400 {"error": "<message>"}`: A text region shows the message in its status line and keeps the editor open with the
  typed text. An auto region shows it in an `invalid-feedback` and reverts its control to the value it had before the
  change.

A closed region (and an auto region) shows a spinner in its corner while a request runs, then a short "Saved" tick.
The status texts are translated in the `{% modals_sidebars_javascript %}` tag.

### Events

* `inline-edit:open`: Dispatched on (or inside) a region, opens its editor. `detail: {select: true}` selects the text,
  e.g. to name a part that was just created.
* `inline-edit:opened`: Dispatched (bubbling) on a region right after its editor was inserted and before it gets
  focus, so a page can unfold a collapsed container around it.
* `inline-edit:closed`: Dispatched (bubbling) on a region after its editor closed and the display is shown again.
* `inline-edit:saved`: See above.

### HTMX swaps

When an htmx swap replaces an element that contains an open editor, the editor element itself moves into the new
region with the same url and field right after the swap (`htmx:afterSwap`, in the same task, so no keystroke is lost),
keeping its text, selection, focus, error and its waiting or running saves. Focus on a region and a fresh "Saved" tick
survive the swap the same way, so an autosave may re-render the region (e.g. through `data-inline-edit-event-after`)
while the user keeps typing. When the new content has no such region, the typed text is saved and the editor is
dropped.
