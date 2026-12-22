import questionary
from prompt_toolkit.mouse_events import MouseButton, MouseEventType
from questionary.prompts.common import InquirerControl


def select(message, choices, *, instant_keys="", **options):
    hint = "Click or use arrow keys"
    if options.get("use_search_filter"):
        hint = "Click, use arrow keys or type to filter"
    elif options.get("use_shortcuts") or instant_keys:
        hint = "Click, use arrow keys or shortcuts"
    question = questionary.select(
        message, choices, mouse_support=True, instruction=f"({hint})", **options
    )
    app = question.application
    menu = next(c for c in app.layout.find_all_controls() if isinstance(c, InquirerControl))
    pressed = None

    def submit(row):
        menu.pointed_at = row
        menu.is_answered = True
        app.exit(result=menu.get_pointed_at().value)

    for row, key in enumerate(instant_keys):
        @app.key_bindings.add(key, eager=True)
        @app.key_bindings.add(key.upper(), eager=True)
        def shortcut(event, index=row):
            submit(index)

    def handle_mouse(event):
        nonlocal pressed
        row = event.position.y
        visible = menu.filtered_choices
        if not 0 <= row < len(visible) or visible[row].disabled:
            pressed = None
            return NotImplemented

        choice = visible[row]
        if event.event_type == MouseEventType.MOUSE_DOWN:
            pressed = choice if event.button == MouseButton.LEFT else None
            if pressed is not None:
                menu.pointed_at = row
        elif event.event_type == MouseEventType.MOUSE_UP:
            # Windows reports NONE on release, so match it to the original left press.
            if pressed is choice and event.button in (MouseButton.LEFT, MouseButton.NONE) and not app.is_done:
                submit(row)
            pressed = None
        else:
            return NotImplemented

    menu.mouse_handler = handle_mouse
    return question


def confirm(message, default=True):
    return select(
        message,
        [questionary.Choice("Yes (Y)", True), questionary.Choice("No (N)", False)],
        default=default,
        instant_keys="yn",
        pointer="➜ ",
    )
