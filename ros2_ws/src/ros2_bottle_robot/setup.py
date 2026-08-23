from setuptools import setup

package_name = 'ros2_bottle_robot'

setup(
    name=package_name,
    version='0.0.1',
    packages=['ros2_bottle_robot'],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='User',
    maintainer_email='user@example.com',
    description='ROS2 package for bottle picking robot',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'perception_node = ros2_bottle_robot.perception_node:main'
        ],
    },
)
