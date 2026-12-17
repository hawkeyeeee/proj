import os
import uuid
import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException, status

S3_ENDPOINT = os.getenv("S3_ENDPOINT", "http://localhost:9000")
S3_BUCKET = os.getenv("S3_BUCKET", "conference-files")
S3_PUBLIC_ENDPOINT = os.getenv("S3_PUBLIC_ENDPOINT", "")  # адрес для браузера, если отличается от S3_ENDPOINT
S3_REGION = os.getenv("S3_REGION", "us-east-1")
S3_ACCESS_KEY = os.getenv("S3_ACCESS_KEY", "minioadmin")
S3_SECRET_KEY = os.getenv("S3_SECRET_KEY", "minioadmin")


class S3StorageService:
    """Обёртка над S3 API для централизованного хранения файлов (разделы 3, 7.9, 10.9)."""

    def __init__(self):
        self.bucket = S3_BUCKET
        self.client = boto3.client(
            "s3",
            endpoint_url=S3_ENDPOINT,
            region_name=S3_REGION,
            aws_access_key_id=S3_ACCESS_KEY,
            aws_secret_access_key=S3_SECRET_KEY,
            config=Config(signature_version="s3v4"),
        )
        # Ссылки для скачивания открывает браузер, поэтому подписываем их публичным адресом.
        self.public_client = boto3.client(
            "s3",
            endpoint_url=S3_PUBLIC_ENDPOINT or S3_ENDPOINT,
            region_name=S3_REGION,
            aws_access_key_id=S3_ACCESS_KEY,
            aws_secret_access_key=S3_SECRET_KEY,
            config=Config(signature_version="s3v4"),
        )

    def build_object_key(self, conference_id: int, doc_type_code: str, filename: str) -> str:
        safe_name = os.path.basename(filename)
        return f"conferences/{conference_id}/{doc_type_code}/{uuid.uuid4().hex}_{safe_name}"

    def upload_file(self, file_obj, s3_key: str, content_type: str | None = None) -> None:
        try:
            extra_args = {"ContentType": content_type} if content_type else {}
            self.client.upload_fileobj(file_obj, self.bucket, s3_key, ExtraArgs=extra_args)
        except (BotoCoreError, ClientError) as exc:
            # Раздел 9.4: при ошибке загрузки в хранилище файл не считается загруженным
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Ошибка загрузки файла в объектное хранилище",
            ) from exc

    def generate_download_url(self, s3_key: str, expires_in: int = 3600) -> str:
        try:
            return self.public_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": s3_key},
                ExpiresIn=expires_in,
            )
        except (BotoCoreError, ClientError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Не удалось сформировать ссылку для скачивания файла",
            ) from exc


def get_s3_service() -> S3StorageService:
    return S3StorageService()