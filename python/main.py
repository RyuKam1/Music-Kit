"""Music Kit: Windows terminal toolkit to download, keep, convert, tag, and redownload music."""

import bootstrap


def main_menu(options):
    from menus import select

    menu = select(
        "What would you like to do? Choose an option:",
        choices=[*options, "Exit (Ctrl+Q / Esc)"],
        pointer="➜ ",
    )

    @menu.application.key_bindings.add("escape", eager=True)
    @menu.application.key_bindings.add("c-q", eager=True)
    def exit_menu(event):
        event.app.exit()

    return menu.ask()


def main():
    bootstrap.installLibs()
    from progress import Progress

    with Progress("Loading...", color="cyan", transient=True) as loading:
        bootstrap.setupTools(loading)

        import pyfiglet
        import converter
        import downloader
        import metadata
        import redownloader
        import settings

        banner = pyfiglet.figlet_format("Music Kit", font="ansi_shadow")

    print(banner)
    options = {
        "Downloader": downloader.downloaderMenu,
        "Format Converter": converter.converterMenu,
        "Metadata Editor": metadata.metadata_menu,
        "Redownloader": redownloader.redownloaderMenu,
        "Settings": settings.settings_menu,
    }
    while (selected := main_menu(options)) in options:
        options[selected]()
    print("Bye!")


if __name__ == "__main__":
    main()