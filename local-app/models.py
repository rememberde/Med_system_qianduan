from sqlalchemy import create_engine, Column, Integer, String, Text, ForeignKey, UniqueConstraint, TIMESTAMP  
from sqlalchemy.ext.declarative import declarative_base  
from sqlalchemy.orm import relationship  

Base = declarative_base()  

class Admin(Base):  
    __tablename__ = 'admin_table'  
    
    admin_id = Column(Integer, primary_key=True, autoincrement=True)  
    username = Column(String(45), nullable=False)  
    password = Column(String(512), nullable=False)  

class User(Base):  
    __tablename__ = 'user_table'  
    
    user_id = Column(Integer, primary_key=True, autoincrement=True)  
    username = Column(String(45), nullable=False, unique=True)  
    password = Column(String(512), nullable=False)  

class Await(Base):  
    __tablename__ = 'await_table'  
    
    await_id = Column(Integer, primary_key=True, autoincrement=True)  
    username = Column(String(45), nullable=False, unique=True)  
    password = Column(String(512), nullable=False)  

class Info(Base):  
    __tablename__ = 'info_table'  
    
    info_id = Column(Integer, primary_key=True, autoincrement=True)  
    user_id = Column(Integer, ForeignKey('user_table.user_id'), nullable=False, unique=True)  
    picture_id = Column(Integer, ForeignKey('picture_table.picture_id'), nullable=False)  
    rect_id = Column(Integer, ForeignKey('info_rect_table.rect_id'), unique=True)  
    polygons_id = Column(Integer, ForeignKey('info_polygons_table.polygons_id'), unique=True)  
    created_at = Column(TIMESTAMP)  
    updated_at = Column(TIMESTAMP)  

    user = relationship("User")  
    picture = relationship("Picture")  
    rect = relationship("InfoRect", back_populates="info")  
    polygons = relationship("InfoPolygons", back_populates="info")  

class InfoRect(Base):  
    __tablename__ = 'info_rect_table'  
    
    rect_id = Column(Integer, primary_key=True, autoincrement=True)  
    coordinate_rect_id = Column(Integer, ForeignKey('coordinate_rect_table.rect_id'), nullable=False, unique=True)  
    yolo_rect_id = Column(Integer, ForeignKey('yolo_rect_table.yolo_id'), nullable=False, unique=True)  

    coordinate_rect = relationship("CoordinateRect")  
    yolo_rect = relationship("YoloRect")  
    info = relationship("Info", back_populates="rect")  

class InfoPolygons(Base):  
    __tablename__ = 'info_polygons_table'  
    
    polygons_id = Column(Integer, primary_key=True, autoincrement=True)  
    coordinate_polygons_id = Column(Integer, ForeignKey('coordinate_polygons_table.polygons_id'), nullable=False, unique=True)  
    yolo_polygons_id = Column(Integer, ForeignKey('yolo_polygons_table.yolo_id'), nullable=False, unique=True)  

    coordinate_polygons = relationship("CoordinatePolygons")  
    yolo_polygons = relationship("YoloPolygons")  
    info = relationship("Info", back_populates="polygons")  

class Picture(Base):  
    __tablename__ = 'picture_table'  
    
    picture_id = Column(Integer, primary_key=True, autoincrement=True)  
    picture_name = Column(String(45), nullable=False)  
    picture_url = Column(String(512))  

class YoloRect(Base):  
    __tablename__ = 'yolo_rect_table'  
    
    yolo_id = Column(Integer, primary_key=True, autoincrement=True)  
    picture_id = Column(Integer, ForeignKey('picture_table.picture_id'), nullable=False, unique=True)  
    yolo_url = Column(Text)  

class YoloPolygons(Base):  
    __tablename__ = 'yolo_polygons_table'  
    
    yolo_id = Column(Integer, primary_key=True, autoincrement=True)  
    picture_id = Column(Integer, ForeignKey('picture_table.picture_id'), nullable=False, unique=True)  
    yolo_url = Column(Text)  

class CoordinateRect(Base):  
    __tablename__ = 'coordinate_rect_table'  
    
    rect_id = Column(Integer, primary_key=True, autoincrement=True)  
    picture_id = Column(Integer, ForeignKey('picture_table.picture_id'), nullable=False)  
    rect_url = Column(String(512))  

class CoordinatePolygons(Base):  
    __tablename__ = 'coordinate_polygons_table'  
    
    polygons_id = Column(Integer, primary_key=True, autoincrement=True)  
    picture_id = Column(Integer, ForeignKey('picture_table.picture_id'), nullable=False)  
    polygons_url = Column(String(512))  

# Create an engine and initialize the database (optional)  
# engine = create_engine('sqlite:///your_database.db')  
# Base.metadata.create_all(engine)