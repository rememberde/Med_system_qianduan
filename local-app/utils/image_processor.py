import cv2

class ImageProcessor:
    def visualize_results(self, image, regions_with_labels):
        """可视化结果并保存图像"""
        img = image.copy()
        labels = []
        for (x, y, s, _), label_count, __ in regions_with_labels:
            labels.append(__)
            cv2.rectangle(img, (x, y), (x+s, y+s), (0, 255, 0), 2)
            cv2.putText(img, str(label_count), (x+5, y+20), 
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
            print("个数: ", label_count)
        import time
        timestamp = str(int(time.time()))
        output_path = '/app/static/images/4.png'
        cv2.imwrite(output_path, img)
        print("成功保存")
        return "/static/images/4.png?t=" + timestamp, labels
