package main

import (
	"log"

	"github.com/gofiber/fiber/v2"
	"github.com/gofiber/fiber/v2/middleware/cors"
	"github.com/gofiber/fiber/v2/middleware/logger"
	"github.com/gofiber/fiber/v2/middleware/recover"

	"ocr-platform/api-gateway/handlers"
	"ocr-platform/api-gateway/models"
	"ocr-platform/api-gateway/services"
)

func main() {
	cfg := services.LoadConfig()

	db, err := services.OpenDatabase(cfg)
	if err != nil {
		log.Fatalf("database connection failed: %v", err)
	}

	if !db.Migrator().HasTable(&models.DocumentJob{}) {
		if err := db.AutoMigrate(&models.DocumentJob{}); err != nil {
			log.Fatalf("database migration failed: %v", err)
		}
	}

	storage, err := services.NewObjectStorage(cfg)
	if err != nil {
		log.Fatalf("minio client init failed: %v", err)
	}

	if err := storage.EnsureBucket(); err != nil {
		log.Fatalf("bucket init failed: %v", err)
	}

	queue, err := services.NewQueueClient(cfg)
	if err != nil {
		log.Fatalf("rabbitmq client init failed: %v", err)
	}
	defer queue.Close()

	app := fiber.New(fiber.Config{
		AppName:           "ocr-api-gateway",
		BodyLimit:         50 * 1024 * 1024, // 50 MB
	})

	app.Use(recover.New())
	app.Use(logger.New())
	app.Use(cors.New())

	deps := handlers.Dependencies{
		DB:      db,
		Storage: storage,
		Queue:   queue,
	}

	api := app.Group("/api/v1")
	api.Post("/upload", deps.UploadDocuments)
	api.Get("/tasks", deps.ListTasks)
	api.Get("/tasks/:id", deps.GetTask)
	api.Put("/tasks/:id", deps.UpdateTask)
	api.Get("/tasks/:id/file", deps.GetTaskFile)

	app.Get("/healthz", func(c *fiber.Ctx) error {
		return c.JSON(fiber.Map{"status": "ok"})
	})

	log.Fatal(app.Listen(":" + cfg.APIPort))
}
