"""Browse and manage the connector readers available in Jarvis."""

import tkinter as tk
import webbrowser


APP_DESCRIPTIONS = {
    "github": "Repositories and pull requests",
    "slack": "Messages and conversations",
    "gmail": "Email messages",
    "google calendar": "Calendar events",
    "google drive": "Files",
    "notion": "Pages",
    "linear": "Issues",
    "todoist": "Tasks",
    "trello": "Boards",
}


def open_connector_settings(parent, connector_vars):
    window = tk.Toplevel(parent)
    window.title("Jarvis Connectors")
    window.geometry("480x560")
    window.configure(bg="#101720")
    window.transient(parent)

    tk.Label(window, text="Connectors", font=("Helvetica Neue", 18, "bold"),
             fg="#E4EDF2", bg="#101720").pack(anchor="w", padx=20, pady=(18, 4))
    tk.Label(window, text="Add apps to Jarvis, then link their accounts in Composio.",
             wraplength=430, justify="left", font=("Helvetica Neue", 10),
             fg="#8FA2B4", bg="#101720").pack(anchor="w", padx=20, pady=(0, 10))

    controls = tk.Frame(window, bg="#101720")
    controls.pack(fill="x", padx=20, pady=(0, 10))
    search = tk.StringVar()
    entry = tk.Entry(controls, textvariable=search, bg="#1A2733", fg="#E4EDF2",
                     insertbackground="#E4EDF2", relief="flat")
    entry.pack(fill="x", ipady=6)

    tabs = tk.Frame(window, bg="#101720")
    tabs.pack(fill="x", padx=20, pady=(0, 8))
    view = tk.StringVar(value="browse")
    buttons = {}
    for key, label in (("added", "My apps"), ("browse", "Browse apps")):
        button = tk.Button(tabs, text=label, relief="flat", padx=12, pady=5,
                           command=lambda key=key: show_view(key))
        button.pack(side="left", padx=(0, 6))
        buttons[key] = button

    body = tk.Frame(window, bg="#101720")
    body.pack(fill="both", expand=True, padx=20)
    canvas = tk.Canvas(body, bg="#101720", highlightthickness=0)
    scrollbar = tk.Scrollbar(body, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    rows = tk.Frame(canvas, bg="#101720")
    item = canvas.create_window((0, 0), window=rows, anchor="nw")
    rows.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))

    def render(*_):
        for child in rows.winfo_children():
            child.destroy()
        for key, button in buttons.items():
            button.configure(bg="#243340" if key == view.get() else "#101720",
                             fg="#72C8D2" if key == view.get() else "#8FA2B4")
        found = False
        for app, variable in connector_vars.items():
            if view.get() == "added" and not variable.get():
                continue
            description = APP_DESCRIPTIONS.get(app, "Read supported app data")
            if search.get().strip().casefold() not in (app + " " + description).casefold():
                continue
            found = True
            row = tk.Frame(rows, bg="#1A2733", padx=12, pady=10)
            row.pack(fill="x", pady=4)
            tk.Button(row, text="Remove" if variable.get() else "Add",
                      command=lambda variable=variable: change(variable),
                      bg="#243340", fg="#72C8D2", relief="flat", padx=10,
                      cursor="hand2").pack(side="right")
            tk.Label(row, text=app.title(), font=("Helvetica Neue", 11, "bold"),
                     fg="#E4EDF2", bg="#1A2733").pack(anchor="w")
            tk.Label(row, text=description, font=("Helvetica Neue", 9),
                     fg="#8FA2B4", bg="#1A2733").pack(anchor="w")
        if not found:
            tk.Label(rows, text="No matching apps.", fg="#8FA2B4", bg="#101720").pack(pady=16)

    def change(variable):
        variable.set(not variable.get())
        render()

    def show_view(key):
        view.set(key)
        render()
        canvas.yview_moveto(0)

    search.trace_add("write", render)
    window.bind("<MouseWheel>", lambda event: canvas.yview_scroll(-1 if event.delta > 0 else 1, "units"))

    footer = tk.Frame(window, bg="#101720")
    footer.pack(fill="x", padx=20, pady=14)
    tk.Button(footer, text="Open Composio", command=lambda: webbrowser.open("https://app.composio.dev/"),
              bg="#243340", fg="#72C8D2", relief="flat", padx=10, pady=7).pack(side="left")

    def close():
        window.grab_release()
        window.destroy()
        parent.grab_set()

    tk.Button(footer, text="Done", command=close, bg="#243340", fg="#72C8D2",
              relief="flat", padx=16, pady=7).pack(side="right")
    window.protocol("WM_DELETE_WINDOW", close)
    window.grab_set()
    show_view("browse")
