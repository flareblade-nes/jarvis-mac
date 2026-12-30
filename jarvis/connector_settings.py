"""Settings for which Composio readers Jarvis may use."""

import tkinter as tk


def open_connector_settings(parent, connector_vars):
    window = tk.Toplevel(parent)
    window.title("Jarvis Connectors")
    window.geometry("460x540")
    window.configure(bg="#101720")
    window.transient(parent)

    tk.Label(window, text="Connectors", font=("Helvetica Neue", 18, "bold"),
             fg="#E4EDF2", bg="#101720").pack(anchor="w", padx=20, pady=(18, 4))
    tk.Label(window, text="Choose which apps Jarvis can read from. Account connections are managed in Composio.",
             wraplength=410, justify="left", font=("Helvetica Neue", 10),
             fg="#8FA2B4", bg="#101720").pack(anchor="w", padx=20, pady=(0, 12))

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

    def scroll(event):
        canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    window.bind("<MouseWheel>", scroll)
    for app, variable in connector_vars.items():
        row = tk.Frame(rows, bg="#1A2733", padx=12, pady=8)
        row.pack(fill="x", pady=4)
        tk.Checkbutton(row, text=app.title(), variable=variable, font=("Helvetica Neue", 11, "bold"),
                       fg="#E4EDF2", bg="#1A2733", selectcolor="#0B1118",
                       activebackground="#1A2733", activeforeground="#72C8D2",
                       highlightthickness=0).pack(anchor="w")
        tk.Label(row, text="Read access in Jarvis · account status not checked",
                 font=("Helvetica Neue", 9), fg="#8FA2B4", bg="#1A2733").pack(anchor="w", padx=22)

    def close():
        window.grab_release()
        window.destroy()
        parent.grab_set()

    tk.Button(window, text="Done", command=close, bg="#243340", fg="#72C8D2",
              relief="flat", padx=16, pady=7).pack(anchor="e", padx=20, pady=14)
    window.protocol("WM_DELETE_WINDOW", close)
    window.grab_set()
