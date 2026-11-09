import torch
import torch.nn as nn

class VGDMiniConvHead(nn.Module):
    def __init__(self, in_channels: int, channels: int = 256, output_channels: int = 256):
        super().__init__()
        self.conv = nn.Sequential(
            nn.Conv2d(in_channels, channels, 3, padding=1),
            nn.ReLU(inplace=True),
            nn.Conv2d(channels, channels, 3, padding=1),
            nn.ReLU(inplace=True),
            nn.Conv2d(channels, output_channels, 3, padding=1),
            nn.ReLU(inplace=True),
        )
        # 权值初始化（可选）
        for m in self.modules():
            if isinstance(m, nn.Conv2d):
                nn.init.kaiming_normal_(m.weight, mode='fan_out', nonlinearity='relu')

    def forward(self, x):
        return self.conv(x)