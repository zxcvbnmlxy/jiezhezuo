"""Point annotation for a single decoded frame. Loaded only for empty CSV coordinates."""
from pathlib import Path

from PIL import Image


def pick_part(frame: Path, action: str, time_ms: int) -> tuple[float, float]:
    try:
        import tkinter as tk
        from PIL import ImageTk
    except ImportError as exc:
        raise RuntimeError("需要带 Tk 的桌面环境，也可以在表格直接填入 x 和 y") from exc
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        raise RuntimeError("当前无法打开标注窗口，可直接填写 CSV 中的 x 和 y") from exc
    root.title("接着做  ·  标注参考帧")
    root.configure(bg="#f3f6f5")
    root.resizable(False, False)
    selected = None
    with Image.open(frame) as picture:
        picture.thumbnail((min(1024, root.winfo_screenwidth() - 120), root.winfo_screenheight() - 240))
        photo = ImageTk.PhotoImage(picture)
    w, h = photo.width(), photo.height()
    tk.Label(root, text=f"{action}    ·    {time_ms / 1000:g} 秒", bg="#f3f6f5",
             fg="#12382f", font=("Microsoft YaHei UI", 15, "bold")).pack(pady=(14, 3))
    tk.Label(root, text="在画面上点选目标零件，点错可重选。", bg="#f3f6f5", fg="#355c52").pack(pady=(0, 10))
    canvas = tk.Canvas(root, width=w, height=h, cursor="crosshair", highlightthickness=0)
    canvas.create_image(0, 0, anchor="nw", image=photo)
    canvas.pack(padx=18)
    confirm = tk.Button(root, text="确认此位置", state="disabled", bg="#006957", fg="white",
                        width=18, relief="flat", command=root.quit)
    confirm.pack(pady=14)

    def select(event):
        nonlocal selected
        x, y = event.x, event.y
        selected = (x / w, y / h)
        radius = min(w, h) * 0.175
        left, top = min(max(0, x - radius), w - 2 * radius), min(max(0, y - radius), h - 2 * radius)
        canvas.delete("point")
        canvas.create_rectangle(left, top, left + 2 * radius, top + 2 * radius,
                                outline="#cefc9c", width=2, tags="point")
        canvas.create_oval(x - 5, y - 5, x + 5, y + 5, fill="#cefc9c", tags="point")
        confirm.configure(state="normal")

    def cancel():
        nonlocal selected
        selected = None
        root.quit()

    root.protocol("WM_DELETE_WINDOW", cancel)
    root.bind("<Escape>", lambda event: cancel())
    canvas.bind("<Button-1>", select)
    try:
        root.mainloop()
    finally:
        root.destroy()
    if selected is None:
        raise ValueError("已取消标注，未发布新资料包")
    return selected
