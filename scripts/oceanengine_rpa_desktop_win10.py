import os

os.environ["OCEANENGINE_RPA_WIN10_COMPAT"] = "1"

if __package__:
    from .oceanengine_rpa_desktop import main
else:
    from oceanengine_rpa_desktop import main


if __name__ == "__main__":
    main()
