
/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!50503 SET NAMES utf8mb4 */;
/*!40103 SET @OLD_TIME_ZONE=@@TIME_ZONE */;
/*!40103 SET TIME_ZONE='+00:00' */;
/*!40014 SET @OLD_UNIQUE_CHECKS=@@UNIQUE_CHECKS, UNIQUE_CHECKS=0 */;
/*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;
/*!40101 SET @OLD_SQL_MODE=@@SQL_MODE, SQL_MODE='NO_AUTO_VALUE_ON_ZERO' */;
/*!40111 SET @OLD_SQL_NOTES=@@SQL_NOTES, SQL_NOTES=0 */;
DROP TABLE IF EXISTS `admin_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `admin_table` (
  `admin_id` int NOT NULL AUTO_INCREMENT,
  `username` varchar(45) NOT NULL,
  `password` varchar(512) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci NOT NULL,
  PRIMARY KEY (`admin_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `await_role_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `await_role_table` (
  `await_role_id` int NOT NULL AUTO_INCREMENT,
  `username` varchar(45) NOT NULL,
  `role_code` varchar(32) NOT NULL,
  PRIMARY KEY (`await_role_id`),
  UNIQUE KEY `username` (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `await_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `await_table` (
  `await_id` int NOT NULL AUTO_INCREMENT,
  `username` varchar(45) NOT NULL,
  `password` varchar(512) NOT NULL,
  PRIMARY KEY (`await_id`),
  UNIQUE KEY `username` (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `coordinate_polygons_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `coordinate_polygons_table` (
  `polygons_id` int NOT NULL AUTO_INCREMENT,
  `picture_id` int NOT NULL,
  `polygons_url` varchar(512) DEFAULT NULL,
  PRIMARY KEY (`polygons_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `coordinate_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `coordinate_table` (
  `rect_id` int NOT NULL AUTO_INCREMENT,
  `picture_id` int NOT NULL,
  `rect_url` varchar(512) DEFAULT NULL,
  PRIMARY KEY (`rect_id`),
  UNIQUE KEY `rect_id` (`rect_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `info_polygons_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `info_polygons_table` (
  `info_polygons_id` int NOT NULL AUTO_INCREMENT,
  `coordinate_polygons_id` int NOT NULL,
  `yolo_polygons_id` int NOT NULL,
  PRIMARY KEY (`info_polygons_id`),
  UNIQUE KEY `coordinate_polygons_id` (`coordinate_polygons_id`),
  UNIQUE KEY `yolo_polygons_id` (`yolo_polygons_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `info_rect_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `info_rect_table` (
  `info_rect_id` int NOT NULL AUTO_INCREMENT,
  `coordinate_rect_id` int NOT NULL,
  `yolo_rect_id` int NOT NULL,
  PRIMARY KEY (`info_rect_id`),
  UNIQUE KEY `coordinate_rect_id` (`coordinate_rect_id`),
  UNIQUE KEY `yolo_rect_id` (`yolo_rect_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `info_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `info_table` (
  `info_id` int NOT NULL AUTO_INCREMENT,
  `user_id` int NOT NULL,
  `info_picture_id` int NOT NULL,
  `info_rect_id` int DEFAULT NULL,
  `info_polygons_id` int DEFAULT NULL,
  `info_mask_id` int DEFAULT NULL,
  PRIMARY KEY (`info_id`),
  UNIQUE KEY `info_id` (`info_id`),
  UNIQUE KEY `user_id` (`user_id`),
  UNIQUE KEY `info_picture_id` (`info_picture_id`),
  UNIQUE KEY `info_rect_id` (`info_rect_id`),
  UNIQUE KEY `info_polygons_id` (`info_polygons_id`),
  UNIQUE KEY `info_mask_id` (`info_mask_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `mask_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `mask_table` (
  `mask_id` int NOT NULL AUTO_INCREMENT,
  `picture_id` int DEFAULT NULL,
  `picture_url` varchar(512) DEFAULT NULL,
  `mask_url` varchar(512) DEFAULT NULL,
  PRIMARY KEY (`mask_id`),
  UNIQUE KEY `mask_id` (`mask_id`),
  UNIQUE KEY `picture_id` (`picture_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `picture_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `picture_table` (
  `picture_id` int NOT NULL AUTO_INCREMENT,
  `picture_name` varchar(45) NOT NULL,
  `picture_url` varchar(512) DEFAULT NULL,
  PRIMARY KEY (`picture_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `qptiff_await_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `qptiff_await_table` (
  `await_id` int NOT NULL AUTO_INCREMENT,
  `username` varchar(45) NOT NULL,
  `password` varchar(512) NOT NULL,
  `role_code` varchar(32) NOT NULL,
  PRIMARY KEY (`await_id`),
  UNIQUE KEY `username` (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `qptiff_notification_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `qptiff_notification_table` (
  `notification_id` int NOT NULL AUTO_INCREMENT,
  `case_id` int NOT NULL,
  `recipient_username` varchar(45) NOT NULL,
  `sender_username` varchar(45) NOT NULL,
  `role_code` varchar(32) DEFAULT NULL,
  `type` varchar(32) NOT NULL,
  `title` varchar(256) NOT NULL,
  `message` text NOT NULL,
  `is_read` tinyint(1) NOT NULL,
  `created_at` datetime NOT NULL,
  PRIMARY KEY (`notification_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `qptiff_user_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `qptiff_user_table` (
  `user_id` int NOT NULL AUTO_INCREMENT,
  `username` varchar(45) NOT NULL,
  `password` varchar(512) NOT NULL,
  `role_code` varchar(32) NOT NULL,
  PRIMARY KEY (`user_id`),
  UNIQUE KEY `username` (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `qptiff_workflow_case_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `qptiff_workflow_case_table` (
  `case_id` int NOT NULL AUTO_INCREMENT,
  `submitter_username` varchar(45) NOT NULL,
  `pathology_no` varchar(128) DEFAULT NULL,
  `patient_name` varchar(128) DEFAULT NULL,
  `gender` varchar(32) DEFAULT NULL,
  `age` varchar(32) DEFAULT NULL,
  `outpatient_no` varchar(128) DEFAULT NULL,
  `bed_no` varchar(128) DEFAULT NULL,
  `sample_id` varchar(128) DEFAULT NULL,
  `submit_doctor` varchar(128) DEFAULT NULL,
  `medical_pdf_name` varchar(256) DEFAULT NULL,
  `medical_pdf_fields_json` text,
  `qptiff_name` varchar(256) NOT NULL,
  `qptiff_md5` varchar(64) NOT NULL,
  `qptiff_meta_json` text,
  `signatures_json` text,
  `status` varchar(32) NOT NULL,
  `created_at` datetime NOT NULL,
  `updated_at` datetime NOT NULL,
  `assigned_doctor_username` varchar(45) DEFAULT NULL,
  `assigned_reviewer_username` varchar(45) DEFAULT NULL,
  `workflow_pdf_path` varchar(512) DEFAULT NULL,
  `reject_reason` text,
  `history_json` text,
  `probe_name` varchar(256) DEFAULT NULL,
  `probe_type` varchar(64) DEFAULT NULL,
  `probe_normal_signal` varchar(64) DEFAULT NULL,
  PRIMARY KEY (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `role_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `role_table` (
  `role_code` varchar(32) NOT NULL,
  `role_name` varchar(64) NOT NULL,
  `role_desc` varchar(255) DEFAULT NULL,
  PRIMARY KEY (`role_code`),
  UNIQUE KEY `role_name` (`role_name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `user_role_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `user_role_table` (
  `user_role_id` int NOT NULL AUTO_INCREMENT,
  `username` varchar(45) NOT NULL,
  `role_code` varchar(32) NOT NULL,
  PRIMARY KEY (`user_role_id`),
  UNIQUE KEY `username` (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `user_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `user_table` (
  `user_id` int NOT NULL AUTO_INCREMENT,
  `username` varchar(45) NOT NULL,
  `password` varchar(500) NOT NULL,
  PRIMARY KEY (`user_id`),
  UNIQUE KEY `user_id_UNIQUE` (`user_id`),
  UNIQUE KEY `username_UNIQUE` (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `yolo_polygons_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `yolo_polygons_table` (
  `yolo_id` int NOT NULL AUTO_INCREMENT,
  `picture_id` int NOT NULL,
  `yolo_url` varchar(512) DEFAULT NULL,
  PRIMARY KEY (`yolo_id`),
  UNIQUE KEY `picture_id` (`picture_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `yolo_rect_table`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `yolo_rect_table` (
  `yolo_id` int NOT NULL AUTO_INCREMENT,
  `picture_id` int NOT NULL,
  `yolo_url` varchar(512) DEFAULT NULL,
  PRIMARY KEY (`yolo_id`),
  UNIQUE KEY `yolo_id` (`yolo_id`),
  UNIQUE KEY `picture_id` (`picture_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40103 SET TIME_ZONE=@OLD_TIME_ZONE */;

/*!40101 SET SQL_MODE=@OLD_SQL_MODE */;
/*!40014 SET FOREIGN_KEY_CHECKS=@OLD_FOREIGN_KEY_CHECKS */;
/*!40014 SET UNIQUE_CHECKS=@OLD_UNIQUE_CHECKS */;
/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
/*!40111 SET SQL_NOTES=@OLD_SQL_NOTES */;

