from django.db import migrations

TABLES = [
    dict(slug="nyota-roulette", name="Nyota Roulette", tagline="European single-zero · racetrack bets", game="roulette",
         category="roulette", min_bet=20, max_bet=250000, betting_seconds=18, is_featured=True, order=1),
    dict(slug="speed-roulette", name="Speed Roulette", tagline="Same wheel, faster rounds", game="roulette",
         category="roulette", min_bet=20, max_bet=50000, betting_seconds=10, order=2),
    dict(slug="safari-baccarat", name="Safari Baccarat", tagline="Punto banco · pairs pay 11:1", game="baccarat",
         category="cards", min_bet=20, max_bet=500000, betting_seconds=14, is_featured=True, order=3),
    dict(slug="andar-bahar-pwani", name="Andar Bahar Pwani", tagline="Joker up — which side matches first?",
         game="andar_bahar", category="cards", min_bet=20, max_bet=100000, betting_seconds=14, order=4),
    dict(slug="kilimanjaro-sic-bo", name="Kilimanjaro Sic Bo", tagline="Three dice · totals up to 60:1",
         game="sicbo", category="dice", min_bet=20, max_bet=100000, betting_seconds=15, is_featured=True, order=5),
]


def seed(apps, schema_editor):
    LiveTable = apps.get_model("livecasino", "LiveTable")
    for t in TABLES:
        LiveTable.objects.update_or_create(slug=t["slug"], defaults=t)


def unseed(apps, schema_editor):
    apps.get_model("livecasino", "LiveTable").objects.filter(slug__in=[t["slug"] for t in TABLES]).delete()


class Migration(migrations.Migration):
    dependencies = [("livecasino", "0001_initial")]
    operations = [migrations.RunPython(seed, unseed)]
