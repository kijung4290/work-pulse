"""워크펄스(WorkPulse) 멀티 해상도 Windows 아이콘(assets/app.ico) 생성 스크립트."""

from pathlib import Path
from PIL import Image, ImageDraw


def generate_icon(out_path: Path) -> None:
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 코발트 딥블루 라운드 스퀘어
    draw.rounded_rectangle([14, 14, 242, 242], radius=56, fill=(29, 78, 216, 255))
    # 미세한 내부 하이라이트 링
    draw.rounded_rectangle([24, 24, 232, 232], radius=48, outline=(96, 165, 250, 90), width=4)

    # 활동 펄스(심박/타임라인 파형)
    pts = [
        (46, 140),
        (84, 140),
        (106, 76),
        (138, 182),
        (166, 108),
        (210, 108),
    ]
    draw.line(pts, fill=(255, 255, 255, 255), width=20, joint="curve")

    # 에메랄드 라이브 도트
    draw.ellipse([178, 42, 214, 78], fill=(52, 211, 153, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(
        out_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Created icon: {out_path}")


if __name__ == "__main__":
    generate_icon(Path(__file__).resolve().parent / "app.ico")
