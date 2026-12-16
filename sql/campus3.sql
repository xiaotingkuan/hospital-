SET NAMES utf8mb4;

INSERT INTO department (campus_id, department_id, name)
VALUES (3, '10000000000000000000000000000003', '全科');

INSERT INTO doctor (campus_id, doctor_id, department_id, user_id, name, title)
VALUES (3, '20000000000000000000000000000003', '10000000000000000000000000000003',
        '30000000000000000000000000000006', '北院区演示医生', '主治医师');
