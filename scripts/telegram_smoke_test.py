import asyncio

from travel_agent.config import settings
from travel_agent.integrations.telegram.client import TelegramClient


async def main() -> None:
    message = (
        "✈️ Go Trip Planner\n\n"
        "Telegram integration smoke test successful!\n"
        "Your travel plans will be delivered here."
    )

    try:
        async with TelegramClient() as client:
            result = await client.send_message(
                chat_id=settings.telegram_chat_id,
                text=message,
            )

        print("Telegram message sent successfully!")
        print(f"Response: {result}")

    except Exception as exc:
        print(f"Telegram smoke test failed: {exc}")
        raise


if __name__ == "__main__":
    asyncio.run(main())
