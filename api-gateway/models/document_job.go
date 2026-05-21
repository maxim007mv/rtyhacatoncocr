package models

import (
	"time"

	"github.com/google/uuid"
	"gorm.io/datatypes"
	"gorm.io/gorm"
)

type JobStatus string

const (
	StatusPending        JobStatus = "PENDING"
	StatusProcessing     JobStatus = "PROCESSING"
	StatusRequiresReview JobStatus = "REQUIRES_REVIEW"
	StatusDone           JobStatus = "DONE"
	StatusFailed         JobStatus = "FAILED"
)

type DocumentJob struct {
	ID               string            `gorm:"type:uuid;primaryKey" json:"id"`
	OriginalFilename string            `gorm:"not null" json:"original_filename"`
	ObjectKey        string            `gorm:"not null;uniqueIndex" json:"object_key"`
	ContentType      string            `gorm:"not null;default:application/pdf" json:"content_type"`
	Status           JobStatus         `gorm:"type:varchar(32);not null;default:PENDING;index" json:"status"`
	ResultData       datatypes.JSONMap `gorm:"type:jsonb;default:'{}'" json:"result_data"`
	ValidationErrors datatypes.JSONMap `gorm:"type:jsonb;default:'{}'" json:"validation_errors"`
	ErrorMessage     string            `gorm:"default:''" json:"error_message"`
	CreatedAt        time.Time         `json:"created_at"`
	UpdatedAt        time.Time         `json:"updated_at"`
}

func (job *DocumentJob) BeforeCreate(_ *gorm.DB) error {
	if job.ID == "" {
		job.ID = uuid.NewString()
	}
	if job.ResultData == nil {
		job.ResultData = datatypes.JSONMap{}
	}
	if job.ValidationErrors == nil {
		job.ValidationErrors = datatypes.JSONMap{}
	}
	return nil
}
