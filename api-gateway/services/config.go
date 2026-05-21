package services

import "os"

type Config struct {
	APIPort          string
	PostgresHost     string
	PostgresPort     string
	PostgresUser     string
	PostgresPassword string
	PostgresDB       string
	RabbitMQHost     string
	RabbitMQPort     string
	RabbitMQUser     string
	RabbitMQPassword string
	RabbitMQQueue    string
	MinioEndpoint    string
	MinioAccessKey   string
	MinioSecretKey   string
	MinioBucket      string
	MinioUseSSL      bool
}

func LoadConfig() Config {
	return Config{
		APIPort:          getEnv("API_PORT", "8080"),
		PostgresHost:     getEnv("POSTGRES_HOST", "localhost"),
		PostgresPort:     getEnv("POSTGRES_PORT", "5432"),
		PostgresUser:     getEnv("POSTGRES_USER", "ocr"),
		PostgresPassword: getEnv("POSTGRES_PASSWORD", "ocr"),
		PostgresDB:       getEnv("POSTGRES_DB", "ocr_platform"),
		RabbitMQHost:     getEnv("RABBITMQ_HOST", "localhost"),
		RabbitMQPort:     getEnv("RABBITMQ_PORT", "5672"),
		RabbitMQUser:     getEnv("RABBITMQ_DEFAULT_USER", "ocr"),
		RabbitMQPassword: getEnv("RABBITMQ_DEFAULT_PASS", "ocr"),
		RabbitMQQueue:    getEnv("RABBITMQ_QUEUE", "ocr_tasks"),
		MinioEndpoint:    getEnv("MINIO_ENDPOINT", "localhost:9000"),
		MinioAccessKey:   getEnv("MINIO_ROOT_USER", "minioadmin"),
		MinioSecretKey:   getEnv("MINIO_ROOT_PASSWORD", "minioadmin"),
		MinioBucket:      getEnv("MINIO_BUCKET", "documents"),
		MinioUseSSL:      getEnv("MINIO_USE_SSL", "false") == "true",
	}
}

func getEnv(key, fallback string) string {
	value := os.Getenv(key)
	if value == "" {
		return fallback
	}
	return value
}
