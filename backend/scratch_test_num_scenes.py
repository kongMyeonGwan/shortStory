from app.services.script_generator import generate_script
import asyncio

async def test():
    print("Testing generate_script logic")
    # We will just print what num_scenes would be. Wait, generate_script is an async function.
    # Actually, let's just read the file and print line 199.
    with open('app/services/script_generator.py', 'r', encoding='utf-8') as f:
        lines = f.readlines()
        for i, line in enumerate(lines):
            if "num_scenes =" in line:
                print(f"Line {i+1}: {line.strip()}")

if __name__ == "__main__":
    asyncio.run(test())
