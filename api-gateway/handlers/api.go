package handlers

import (
	"errors"
	"fmt"
	"path/filepath"
	"strings"

	"github.com/gofiber/fiber/v2"
	"github.com/google/uuid"
	"gorm.io/datatypes"
	"gorm.io/gorm"

	"ocr-platform/api-gateway/models"
	"ocr-platform/api-gateway/services"
)

type Dependencies struct {
	DB      *gorm.DB
	Storage *services.ObjectStorage
	Queue   *services.QueueClient
}

type uploadResponseItem struct {
	ID       string           `json:"id"`
	Filename string           `json:"filename"`
	Status   models.JobStatus `json:"status"`
}

type updateTaskPayload struct {
	Status           *models.JobStatus `json:"status"`
	ResultData       map[string]any    `json:"result_data"`
	ValidationErrors map[string]any    `json:"validation_errors"`
}

func (d Dependencies) UploadDocuments(c *fiber.Ctx) error {
	form, err := c.MultipartForm()
	if err != nil {
		return fiber.NewError(fiber.StatusBadRequest, "invalid multipart payload")
	}

	files := form.File["files"]
	if len(files) == 0 {
		for _, items := range form.File {
			files = append(files, items...)
		}
	}

	if len(files) == 0 {
		return fiber.NewError(fiber.StatusBadRequest, "no files provided")
	}

	results := make([]uploadResponseItem, 0, len(files))

	for _, fileHeader := range files {
		normalizedFilename := normalizeUploadedFilename(fileHeader.Filename)
		jobID := uuid.NewString()
		job := models.DocumentJob{
			ID:               jobID,
			OriginalFilename: normalizedFilename,
			ObjectKey:        fmt.Sprintf("%s/%s", jobID, sanitizeFilename(normalizedFilename)),
			ContentType:      firstNonEmpty(fileHeader.Header.Get("Content-Type"), "application/pdf"),
			Status:           models.StatusPending,
			ResultData:       datatypes.JSONMap{},
			ValidationErrors: datatypes.JSONMap{},
		}

		if err := d.DB.Create(&job).Error; err != nil {
			return fiber.NewError(fiber.StatusInternalServerError, "failed to create task")
		}

		stream, err := fileHeader.Open()
		if err != nil {
			_ = d.DB.Model(&job).Updates(map[string]any{
				"status":        models.StatusFailed,
				"error_message": "unable to read uploaded file",
			}).Error
			return fiber.NewError(fiber.StatusBadRequest, "failed to open uploaded file")
		}

		uploadErr := d.Storage.Upload(c.UserContext(), job.ObjectKey, stream, fileHeader.Size, job.ContentType)
		closeErr := stream.Close()
		if uploadErr != nil || closeErr != nil {
			_ = d.DB.Model(&job).Updates(map[string]any{
				"status":        models.StatusFailed,
				"error_message": "upload to object storage failed",
			}).Error
			if uploadErr != nil {
				return fiber.NewError(fiber.StatusInternalServerError, "failed to upload file to storage")
			}
			return fiber.NewError(fiber.StatusInternalServerError, "failed to close uploaded file stream")
		}

		if err := d.Queue.PublishOCRTask(c.UserContext(), job.ID, job.ObjectKey, job.OriginalFilename); err != nil {
			_ = d.DB.Model(&job).Updates(map[string]any{
				"status":        models.StatusFailed,
				"error_message": "failed to enqueue OCR job",
			}).Error
			return fiber.NewError(fiber.StatusInternalServerError, "failed to enqueue OCR task")
		}

		results = append(results, uploadResponseItem{
			ID:       job.ID,
			Filename: normalizedFilename,
			Status:   models.StatusPending,
		})
	}

	return c.Status(fiber.StatusAccepted).JSON(fiber.Map{
		"items": results,
		"count": len(results),
	})
}

func (d Dependencies) ListTasks(c *fiber.Ctx) error {
	var tasks []models.DocumentJob
	if err := d.DB.Order("updated_at desc").Limit(200).Find(&tasks).Error; err != nil {
		return fiber.NewError(fiber.StatusInternalServerError, "failed to load tasks")
	}
	return c.JSON(fiber.Map{
		"items": tasks,
	})
}

func (d Dependencies) GetTask(c *fiber.Ctx) error {
	task, err := d.loadTask(c.Params("id"))
	if err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return fiber.NewError(fiber.StatusNotFound, "task not found")
		}
		return fiber.NewError(fiber.StatusInternalServerError, "failed to load task")
	}
	return c.JSON(task)
}

func (d Dependencies) UpdateTask(c *fiber.Ctx) error {
	task, err := d.loadTask(c.Params("id"))
	if err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return fiber.NewError(fiber.StatusNotFound, "task not found")
		}
		return fiber.NewError(fiber.StatusInternalServerError, "failed to load task")
	}

	payload := updateTaskPayload{}
	if err := c.BodyParser(&payload); err != nil {
		return fiber.NewError(fiber.StatusBadRequest, "invalid task payload")
	}

	if payload.Status == nil {
		status := models.StatusDone
		payload.Status = &status
	}

	updates := map[string]any{
		"status": *payload.Status,
	}
	if payload.ResultData != nil {
		updates["result_data"] = datatypes.JSONMap(payload.ResultData)
	}
	if payload.ValidationErrors != nil {
		updates["validation_errors"] = datatypes.JSONMap(payload.ValidationErrors)
	}

	if err := d.DB.Model(task).Updates(updates).Error; err != nil {
		return fiber.NewError(fiber.StatusInternalServerError, "failed to update task")
	}

	updated, err := d.loadTask(task.ID)
	if err != nil {
		return fiber.NewError(fiber.StatusInternalServerError, "failed to reload task")
	}
	return c.JSON(updated)
}

func (d Dependencies) GetTaskFile(c *fiber.Ctx) error {
	task, err := d.loadTask(c.Params("id"))
	if err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return fiber.NewError(fiber.StatusNotFound, "task not found")
		}
		return fiber.NewError(fiber.StatusInternalServerError, "failed to load task")
	}

	object, err := d.Storage.Open(c.UserContext(), task.ObjectKey)
	if err != nil {
		return fiber.NewError(fiber.StatusNotFound, "file not found in storage")
	}

	c.Set(fiber.HeaderContentType, firstNonEmpty(object.ContentType, "application/pdf"))
	if object.Size > 0 {
		c.Set(fiber.HeaderContentLength, fmt.Sprintf("%d", object.Size))
	}
	return c.SendStream(object.Reader, int(object.Size))
}

func (d Dependencies) loadTask(id string) (*models.DocumentJob, error) {
	task := &models.DocumentJob{}
	err := d.DB.First(task, "id = ?", id).Error
	return task, err
}

func sanitizeFilename(name string) string {
	safe := strings.Map(func(r rune) rune {
		switch {
		case r >= 'a' && r <= 'z':
			return r
		case r >= 'A' && r <= 'Z':
			return r
		case r >= '0' && r <= '9':
			return r
		case r == '.', r == '-', r == '_':
			return r
		default:
			return '_'
		}
	}, filepath.Base(name))
	if safe == "" {
		return "document.pdf"
	}
	return safe
}

func normalizeUploadedFilename(name string) string {
	base := strings.TrimSpace(filepath.Base(name))
	if base == "" {
		return "document.pdf"
	}

	lower := strings.ToLower(base)
	pdfIndex := strings.LastIndex(lower, ".pdf")
	if pdfIndex >= 0 {
		normalized := strings.TrimSpace(base[:pdfIndex+4])
		if normalized != "" {
			return normalized
		}
	}

	return base
}

func firstNonEmpty(values ...string) string {
	for _, value := range values {
		if strings.TrimSpace(value) != "" {
			return value
		}
	}
	return ""
}
