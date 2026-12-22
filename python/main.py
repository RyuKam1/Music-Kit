import sys

import bootstrap


def main_menu(options):
    from menus import select

    menu = select(
        "What would you like to do? Choose an option:",
        choices=[*options, "Exit (Q / Esc)"],
        pointer="➜ ",
    )

    @menu.application.key_bindings.add("escape", eager=True)
    @menu.application.key_bindings.add("q", eager=True)
    @menu.application.key_bindings.add("Q", eager=True)
    def exit_menu(event):
        event.app.exit()

    return menu.ask()


def main():
    if sys.stdout.isatty():
        print("\n Loading...", end="\r", flush=True)
    bootstrap.run()

    import pyfiglet

    import converter
    import downloader
    import redownloader

    print(pyfiglet.figlet_format("Music Kit", font="ansi_shadow"))
    options = {
        "Music Downloader": downloader.downloaderMenu,
        "Format Converter": converter.converterMenu,
        "Redownloader": redownloader.redownloaderMenu,
    }
    while (selected := main_menu(options)) in options:
        options[selected]()
    print("Bye!")


if __name__ == "__main__":
    main()