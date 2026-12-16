import bootstrap
print("\n Loading... \n ")
bootstrap.run()

# continue importing after bootstrap is success
import questionary
import downloader
import converter

print("\n Music Kit \n ")

options = ["Music Downloader", "Format Converter", "Redownloader", "Exit"]

while True:
    selected = questionary.select(
        "What would you like to do? Choose an option:",
        choices=options,
        # pointer="👉"
        pointer="➜ "
    ).ask()

    if selected != "Exit" and selected != None:
        if selected == "Music Downloader":
            downloader.downloaderMenu()
        elif selected == "Format Converter":
            converter.converterMenu()
        elif selected == "Redownloader":
            print("This will be coming in the new update")

    else:
        print("Bye!")
        break
