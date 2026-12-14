import converter
import downloader
import questionary

print("\n Download music with Music Kit \n ")

options = ["Music Downloader", "Format Converter", "Redownloader", "Exit"]

while True:
    selected = questionary.select(
        "Choose an option:",
        choices=options,
        # pointer="👉"
        pointer="➜ "
    ).ask()

    if selected != "Exit" and selected != None:
        if selected == "Music Downloader":
            downloader.downloaderMenu()
        elif selected == "Format Converter":
            converter.converterMenu()

    else:
        print("Bye!")
        break
