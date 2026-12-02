import boto3
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from livreurs_app.models import Livreur

DOCS_FIELD = {
    "cni_recto": "photo_cni_recto",
    "cni_verso": "photo_cni_verso",
    "selfie": "photo_selfie",
}

def _get_s3_private_client():
    kwargs = {"region_name": settings.AWS_S3_REGION_NAME}
    if getattr(settings, "AWS_ACCESS_KEY_ID", None) and getattr(settings, "AWS_SECRET_ACCESS_KEY", None):
        kwargs["aws_access_key_id"] = settings.AWS_ACCESS_KEY_ID
        kwargs["aws_secret_access_key"]= settings.AWS_SECRET_ACCESS_KEY
    return boto3.client("s3", **kwargs)


@login_required
def livreur_document_view(request, livreur_id, doc_type):
    field_name = DOCS_FIELD.get(doc_type)
    if not field_name:
        raise Http404("type de documents invalide")
    
    livreur = get_object_or_404(
        Livreur.objects.select_related("user"),
        pk=livreur_id
        )
    
    if request.user != livreur.user and not request.user.is_staff:
        raise PermissionDenied("Vousn n'êtes pas autorisé à consulter ce document.")
    
    file_field = getattr(livreur, field_name)
    if not file_field or not file_field.name:
        raise Http404("Document introuvable.")
    
    s3_client = _get_s3_private_client()
    presigned_url = s3_client.generate_presigned_url(
        "get_object",
        Params={
            "Bucket":settings.AWS_PRIVATE_STORAGE_BUCKET_NAME,
            "Key":file_field.name.lstrip("/")
        },
        ExpiresIn=60,
    )
    
    return HttpResponseRedirect(presigned_url)
    
    
