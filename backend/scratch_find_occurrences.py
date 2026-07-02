from pathlib import Path

def main():
    file_path = Path("app/services/script_generator.py")
    if not file_path.exists():
         file_path = Path("backend/app/services/script_generator.py")
         
    content = file_path.read_text(encoding="utf-8")
    lines = content.splitlines()
    
    for i, line in enumerate(lines):
        if "is_absolute_last_card" in line:
            print(f"Line {i+1}: {repr(line)}")
            # print surrounding 5 lines
            for j in range(max(0, i-5), min(len(lines), i+6)):
                print(f"  [{j+1}] {repr(lines[j])}")

if __name__ == "__main__":
    main()
