from pathlib import Path

from django.conf import settings
from django.core.files.base import File
from django.core.files.storage import storages
from django.core.management.base import BaseCommand

from livreurs_app.models import Livreur


PRIVATE_FIELDS = ("photo_cni_recto", "photo_cni_verso", "photo_selfie")


class Command(BaseCommand):
    help = "Copie les fichiers privés locaux existants (CNI et selfies) vers le stockage S3 privé."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Simule la migration sans rien envoyer sur S3.",
        )
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Écrase le fichier sur S3 même s'il existe déjà.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        overwrite = options["overwrite"]

        media_root = Path(getattr(settings, "MEDIA_ROOT", ""))
        if not media_root or not media_root.exists():
            self.stdout.write(self.style.WARNING("MEDIA_ROOT introuvable ou vide, aucun fichier local à copier."))
            return

        private_storage = storages["private"]
        copied = 0
        skipped = 0
        missing = 0

        livreurs = Livreur.objects.all()

        for livreur in livreurs:
            for field_name in PRIVATE_FIELDS:
                field = getattr(livreur, field_name, None)
                rel_name = getattr(field, "name", None)
                if not rel_name:
                    continue

                # Nettoie un éventuel préfixe 'media/' si le chemin en base l'incluait
                clean_rel_path = rel_name.lstrip("/")
                if clean_rel_path.startswith("media/"):
                    clean_rel_path = clean_rel_path[len("media/"):]

                local_path = media_root / clean_rel_path
                if not local_path.is_file():
                    missing += 1
                    self.stdout.write(
                        self.style.WARNING(f"[MANQUANT] Livreur #{livreur.pk} ({field_name}) : {local_path}")
                    )
                    continue

                if not overwrite and private_storage.exists(clean_rel_path):
                    skipped += 1
                    self.stdout.write(f"[IGNORÉ - DÉJÀ SUR S3] {clean_rel_path}")
                    continue

                if dry_run:
                    copied += 1
                    self.stdout.write(f"[DRY-RUN] Copierait {local_path} -> s3 ({clean_rel_path})")
                    continue

                if overwrite and private_storage.exists(clean_rel_path):
                    private_storage.delete(clean_rel_path)

                with local_path.open("rb") as f:
                    private_storage.save(clean_rel_path, File(f))

                copied += 1
                self.stdout.write(self.style.SUCCESS(f"[COPIÉ] {local_path} -> {clean_rel_path}"))

        self.stdout.write("")
        self.stdout.write(
            self.style.SUCCESS(
                f"Terminé — copiés/simulés : {copied}, ignorés : {skipped}, introuvables en local : {missing}."
            )
        )