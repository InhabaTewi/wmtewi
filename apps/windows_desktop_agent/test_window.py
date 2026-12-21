import tkinter as tk
from tkinter import ttk


def main() -> None:
    root = tk.Tk()
    root.title("WMTEWI Desktop Agent Isolated Form")
    root.geometry("560x360+120+120")
    root.resizable(False, False)

    frame = ttk.Frame(root, padding=24)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Display name").grid(row=0, column=0, sticky="w", pady=8)
    name = ttk.Entry(frame, width=42)
    name.insert(0, "Synthetic User")
    name.grid(row=0, column=1, sticky="ew", pady=8)
    ttk.Label(frame, text="Response mode").grid(row=1, column=0, sticky="w", pady=8)
    mode = ttk.Combobox(frame, values=("Brief", "Friendly", "Detailed"), state="readonly")
    mode.current(0)
    mode.grid(row=1, column=1, sticky="ew", pady=8)
    status = ttk.Label(frame, text="Ready", name="result-status")
    status.grid(row=2, column=0, columnspan=2, sticky="w", pady=12)

    def submit() -> None:
        status.configure(text=f"Submitted: {name.get()} / {mode.get()}")
        submit_button.configure(state="disabled")

    submit_button = ttk.Button(frame, text="Submit isolated test", command=submit)
    submit_button.grid(row=3, column=1, sticky="e", pady=16)
    frame.columnconfigure(1, weight=1)
    root.mainloop()


if __name__ == "__main__":
    main()
