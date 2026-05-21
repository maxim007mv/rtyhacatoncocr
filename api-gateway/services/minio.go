package services

import (
	"context"
	"io"

	"github.com/minio/minio-go/v7"
	"github.com/minio/minio-go/v7/pkg/credentials"
)

type ObjectStorage struct {
	client *minio.Client
	bucket string
}

type ObjectStream struct {
	Reader      io.ReadCloser
	ContentType string
	Size        int64
}

func NewObjectStorage(cfg Config) (*ObjectStorage, error) {
	client, err := minio.New(cfg.MinioEndpoint, &minio.Options{
		Creds:  credentials.NewStaticV4(cfg.MinioAccessKey, cfg.MinioSecretKey, ""),
		Secure: cfg.MinioUseSSL,
	})
	if err != nil {
		return nil, err
	}

	return &ObjectStorage{
		client: client,
		bucket: cfg.MinioBucket,
	}, nil
}

func (s *ObjectStorage) EnsureBucket() error {
	ctx := context.Background()
	exists, err := s.client.BucketExists(ctx, s.bucket)
	if err != nil {
		return err
	}
	if exists {
		return nil
	}
	return s.client.MakeBucket(ctx, s.bucket, minio.MakeBucketOptions{})
}

func (s *ObjectStorage) Upload(ctx context.Context, objectKey string, reader io.Reader, size int64, contentType string) error {
	_, err := s.client.PutObject(ctx, s.bucket, objectKey, reader, size, minio.PutObjectOptions{
		ContentType: contentType,
	})
	return err
}

func (s *ObjectStorage) Open(ctx context.Context, objectKey string) (*ObjectStream, error) {
	object, err := s.client.GetObject(ctx, s.bucket, objectKey, minio.GetObjectOptions{})
	if err != nil {
		return nil, err
	}

	stat, err := object.Stat()
	if err != nil {
		_ = object.Close()
		return nil, err
	}

	return &ObjectStream{
		Reader:      object,
		ContentType: stat.ContentType,
		Size:        stat.Size,
	}, nil
}
